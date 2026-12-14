#!/usr/bin/env python3
"""On-demand Intel camera pipeline. Run as the Plasma user.
Install: python3 galaxybook-hardware-camera-v10.py --install
Check:   python3 galaxybook-hardware-camera-v10.py --verify
Undo:    python3 galaxybook-hardware-camera-v10.py --remove
Uses the existing camera-relay monitor and loopback; do not uninstall them.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import shutil
import stat
import subprocess as sp
import sys
import tempfile
import time

HOME = Path.home()
CONFIG = Path(os.environ.get('XDG_CONFIG_HOME', HOME / '.config'))
DATA = Path(os.environ.get('XDG_DATA_HOME', HOME / '.local/share'))
STATE = Path(os.environ.get('XDG_STATE_HOME', HOME / '.local/state')) / 'galaxybook-camera-v10'
RUNTIME = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}'))
HELPER = HOME / '.local/bin/galaxybook-hardware-camera-v10.py'
SETTINGS = CONFIG / 'galaxybook-camera/v10.json'
DROPIN = CONFIG / 'systemd/user/camera-relay.service.d/zz-galaxybook-hardware-v10.conf'
MANIFEST = STATE / 'install.json'
MONITOR = Path('/usr/local/bin/camera-relay-monitor')
PREFIX = DATA / 'galaxybook-camera/intel-hal-preview'
UNIT = 'camera-relay.service'
OTHER_UNITS = ['galaxybook-camera-feed.service', 'galaxybook-hardware-camera.service']


def run(args, check=True, **kw):
    p = sp.run([str(a) for a in args], text=True, capture_output=True, timeout=kw.pop('timeout', 25), **kw)
    if check and p.returncode:
        raise RuntimeError((p.stderr or p.stdout or 'Command failed').strip()[-1800:])
    return p


def ctl(*args, check=True):
    return run(['systemctl', '--user', *args], check=check)


def atomic(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.gb-v10-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def sensor():
    for node in Path('/sys/class/video4linux').glob('v4l-subdev*'):
        if (node / 'name').is_file() and 'ov02e10' in (node / 'name').read_text().lower():
            return Path('/dev') / node.name
    raise RuntimeError('OV02E10 is unavailable. Open camera privacy with Fn+F11, close camera apps and retry.')


def loopbacks():
    found = []
    for node in Path('/sys/class/video4linux').glob('video*'):
        dev = Path('/dev') / node.name
        p = run(['v4l2-ctl', '-d', dev, '--info'], check=False)
        if p.returncode == 0 and 'v4l2 loopback' in p.stdout.lower():
            found.append(str(dev))
    return sorted(found)


def settings():
    return json.loads(SETTINGS.read_text())


def capture_command():
    return ['gst-launch-1.0', '-e', 'icamerasrc', '!',
            'video/x-raw(memory:DMABuf),format=DMA_DRM,drm-format=NV12,width=1920,height=1080', '!',
            'glupload', '!', 'glcolorconvert', '!', 'gldownload', '!', 'video/x-raw,format=NV12', '!',
            'videoflip', 'method=rotate-180', '!', 'videoconvert', '!',
            'video/x-raw,format=YUY2,width=1920,height=1080', '!', 'fdsink', 'fd=3', 'sync=false']


def capture():
    # The monitor supplies fd 3. Never open the loopback a second time for writing.
    if not stat.S_ISFIFO(os.fstat(3).st_mode):
        raise RuntimeError('Capture must be started by the on-demand monitor.')
    dev = sensor()
    if not os.access(dev, os.R_OK | os.W_OK):
        raise RuntimeError(f'No read/write access to {dev}; sensor permissions need repair.')
    run(['v4l2-ctl', '-d', dev, '--set-ctrl=horizontal_flip=0,vertical_flip=0'])
    env = os.environ.copy()
    env['LD_LIBRARY_PATH'] = str(PREFIX / 'lib') + (':' + env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else '')
    env['GST_PLUGIN_PATH_1_0'] = str(PREFIX / 'lib/gstreamer-1.0')
    env['GST_REGISTRY'] = str(DATA / 'galaxybook-camera/gstreamer-hardware-camera-v10.bin')
    # These select the former software stack and must not select camera processing here.
    env.pop('LIBCAMERA_IPA_CONFIG_PATH', None)
    env.pop('LIBCAMERA_SOFTISP_MODE', None)
    os.set_inheritable(3, True)
    cmd = capture_command()
    os.execvpe(cmd[0], cmd, env)


def monitor():
    device = settings()['device']
    devices = loopbacks()
    if device not in devices:
        raise RuntimeError(f'{device} is not the configured v4l2loopback device; no other video device will be used.')
    print('V10: idle monitor; Intel capture starts only when a camera client requests frames.', flush=True)
    os.execv(str(MONITOR), [str(MONITOR), device, '1920', '1080', '--', '/usr/bin/python3', str(HELPER), '--capture'])


def active_pipeline():
    # Scope to descendants of this service, not another user's camera process.
    main = ctl('show', UNIT, '-p', 'MainPID', '--value', check=False).stdout.strip()
    if not main.isdigit() or int(main) <= 0:
        return []
    records = {}
    for entry in Path('/proc').glob('[0-9]*'):
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            status = (entry / 'status').read_text()
            parent = int(next(x.split()[1] for x in status.splitlines() if x.startswith('PPid:')))
            cmd = (entry / 'cmdline').read_bytes().split(b'\0')
            records[int(entry.name)] = (parent, cmd)
        except (OSError, ValueError, StopIteration):
            pass
    descendants = {int(main)}
    for _ in range(20):
        new = descendants | {pid for pid, (parent, _) in records.items() if parent in descendants}
        if new == descendants:
            break
        descendants = new
    return [pid for pid in descendants if pid in records and b'icamerasrc' in records[pid][1]]


def verify():
    print('Close Kamoso, NectarLink and all camera tabs before this check.', flush=True)
    if ctl('is-active', '--quiet', UNIT, check=False).returncode:
        raise RuntimeError('Camera service is not active. Check journalctl --user -u camera-relay.service -n 50')
    time.sleep(5)
    if active_pipeline():
        raise RuntimeError('Capture is already running: an app is still using the virtual camera. Close it and rerun --verify.')
    print('PASS: monitor active, Intel capture idle.', flush=True)
    device = settings()['device']
    with tempfile.TemporaryFile(mode='w+') as log:
        child = sp.Popen(['v4l2-ctl', '-d', device, '--stream-mmap=3', '--stream-to=/dev/null'],
                         stdout=log, stderr=log, start_new_session=True)
        try:
            started = False
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline and child.poll() is None:
                if active_pipeline():
                    started = True
                    break
                time.sleep(.5)
            if not started:
                raise RuntimeError('The test reader did not start the Intel capture pipeline. See the camera-relay journal.')
            time.sleep(4)
            if child.poll() is not None or not active_pipeline():
                raise RuntimeError('Intel capture started but failed during the test. See the camera-relay journal.')
            print('PASS: opening the virtual camera started Intel capture.', flush=True)
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=4)
                except sp.TimeoutExpired:
                    child.kill()
                    child.wait()
    deadline = time.monotonic() + 18
    while time.monotonic() < deadline:
        if not active_pipeline():
            print('PASS: closing the test reader stopped Intel capture.', flush=True)
            print('This checks process start/stop. Confirm live picture, orientation and noise in Brave separately.')
            return
        time.sleep(.5)
    raise RuntimeError('Capture remained active. Another app may hold the camera, or monitor detection needs review. No automatic-stop PASS.')


def camera_node():
    device = settings()['device']
    suffix = '_sys_devices_virtual_video4linux_' + Path(device).name
    objects = json.loads(run(['pw-dump']).stdout)
    for obj in objects:
        props = (obj.get('info') or {}).get('props') or {}
        if props.get('media.class') != 'Video/Source':
            continue
        if (props.get('api.v4l2.path') == device or props.get('api.v4l2.device.path') == device
                or props.get('node.name', '').endswith(suffix)
                or props.get('object.path', '') == 'v4l2:' + device):
            return obj['id']
    raise RuntimeError('PipeWire has not exposed the loopback camera. Reopen your session, or share pw-dump camera properties; do not restart audio services.')


def kamoso():
    lock = open(RUNTIME / 'galaxybook-kamoso.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    if run(['pgrep', '-u', str(os.getuid()), '-x', 'kamoso'], check=False).returncode == 0:
        raise RuntimeError('Quit the existing Kamoso process before opening it again.')
    ctl('start', UNIT)
    node = camera_node()
    run(['kwriteconfig6', '--file', 'kamosorc', '--group', 'WebcamSettings', '--key', 'deviceObjectId', str(node)])
    env = os.environ.copy()
    # Retain v8/v9's protection against libcamera probing the physical sensor.
    with tempfile.TemporaryDirectory(prefix='galaxybook-kamoso-v10-', dir=RUNTIME) as temp:
        plugins = Path(temp)
        for p in Path('/usr/lib64/gstreamer-1.0').glob('libgst*.so'):
            if p.name != 'libgstlibcamera.so':
                (plugins / p.name).symlink_to(p)
        if not (plugins / 'libgstpipewire.so').exists():
            raise RuntimeError('pipewire-gstreamer is required for Kamoso.')
        env.update(GST_PLUGIN_PATH_1_0='', GST_PLUGIN_SYSTEM_PATH_1_0=temp, GST_REGISTRY_1_0=str(plugins / 'registry.bin'))
        app = sp.Popen(['kamoso'], env=env)
        def stop(*_):
            if app.poll() is None:
                app.terminate()
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        app.wait()


def snapshot(path):
    if path.is_symlink():
        raise RuntimeError(f'Refusing to replace a symlink: {path}')
    if path.exists():
        return {'data': path.read_bytes().hex(), 'mode': stat.S_IMODE(path.stat().st_mode)}
    return None


def restore_files(manifest):
    for name, old in manifest['before'].items():
        path = Path(name)
        if old is None:
            path.unlink(missing_ok=True)
        else:
            atomic(path, bytes.fromhex(old['data']), old['mode'])


def unit_state(name):
    return {'enabled': ctl('is-enabled', name, check=False).stdout.strip(),
            'active': ctl('is-active', '--quiet', name, check=False).returncode == 0}


def restore_services(manifest):
    ctl('daemon-reload')
    for unit, old in manifest['services'].items():
        if old['enabled'] == 'enabled':
            ctl('enable', unit, check=False)
        elif old['enabled'] == 'disabled':
            ctl('disable', unit, check=False)
        if old['active']:
            ctl('start', unit, check=False)


def preflight(device_arg=None):
    for cmd in ['gst-launch-1.0', 'v4l2-ctl', 'pw-dump', 'kamoso', 'kwriteconfig6']:
        if not shutil.which(cmd):
            raise RuntimeError(f'{cmd} is required. This installer supports the Fedora Kamoso package.')
    if not MONITOR.is_file() or not os.access(MONITOR, os.X_OK):
        raise RuntimeError('The existing camera-relay-monitor is required. Keep Camera Relay installed.')
    if not Path('/dev/ipu7-psys0').is_char_device():
        raise RuntimeError('The IPU7 PSYS device is unavailable. Check the kernel and firmware setup in the README.')
    if not (PREFIX / 'lib/gstreamer-1.0/libgsticamerasrc.so').is_file():
        raise RuntimeError('The Intel plugin is missing from its persistent home directory. Run scripts/build-icamerasrc.sh first.')
    dev = sensor()
    if not os.access(dev, os.R_OK | os.W_OK):
        raise RuntimeError(f'Your user needs read/write access to {dev}.')
    candidates = loopbacks()
    if device_arg:
        if device_arg not in candidates:
            raise RuntimeError('--device must identify an existing v4l2loopback device.')
        device = device_arg
    elif len(candidates) == 1:
        device = candidates[0]
    else:
        raise RuntimeError('Expected one loopback device. Specify --device /dev/videoN. Found: ' + ', '.join(candidates))
    if ctl('show', UNIT, '-p', 'LoadState', '--value', check=False).stdout.strip() != 'loaded':
        raise RuntimeError('The existing camera-relay.service must remain installed for privacy integration and rollback.')
    if run(['pgrep', '-u', str(os.getuid()), '-x', 'kamoso'], check=False).returncode == 0:
        raise RuntimeError('Close Kamoso before installation.')
    return device


def install(device_arg=None):
    if MANIFEST.exists():
        raise RuntimeError('V10 is already installed. Use --verify, --status or --remove; no files overwritten.')
    device = preflight(device_arg)
    desktop = DATA / 'applications/org.kde.kamoso.desktop'
    files = {
        HELPER: (Path(__file__).read_bytes(), 0o755),
        SETTINGS: ((json.dumps({'device': device}) + '\n').encode(), 0o644),
        DROPIN: (('''[Service]
Type=simple
ExecStartPre=
ExecStart=
ExecStart=/usr/bin/python3 "%h/.local/bin/galaxybook-hardware-camera-v10.py" --monitor
ExecStartPost=
ExecStop=
ExecStopPost=
Restart=on-failure
RestartSec=3
KillMode=control-group
TimeoutStopSec=12
''').encode(), 0o644),
        desktop: (('''[Desktop Entry]
Type=Application
Name=Kamoso
GenericName=Camera
Exec=/usr/bin/python3 "''' + str(HELPER).replace('%', '%%') + '''" --kamoso
DBusActivatable=false
Icon=kamoso
Terminal=false
Categories=AudioVideo;Video;
X-GalaxyBookCameraOverride=true
''').encode(), 0o644),
    }
    # Hide stale manual launchers and the old tray only; keep every executable.
    appdir = DATA / 'applications'
    for name in ['galaxybook-kamoso-camera.desktop', 'galaxybook-start-browser-camera.desktop', 'galaxybook-stop-browser-camera.desktop']:
        p = appdir / name
        if p.exists():
            files[p] = (b'[Desktop Entry]\nType=Application\nName=Superseded Galaxy Book Camera\nHidden=true\n', 0o644)
    for root in [CONFIG / 'autostart', Path('/etc/xdg/autostart')]:
        if root.is_dir():
            for p in root.glob('*.desktop'):
                if 'camera-relay-systray' in p.read_text(errors='replace'):
                    files[CONFIG / 'autostart' / p.name] = (b'[Desktop Entry]\nType=Application\nName=Camera Relay Tray\nHidden=true\n', 0o644)
    manifest = {'before': {str(p): snapshot(p) for p in files},
                'after': {str(p): hashlib.sha256(data).hexdigest() for p, (data, _) in files.items()},
                'services': {name: unit_state(name) for name in [UNIT, *OTHER_UNITS]}}
    STATE.mkdir(parents=True, exist_ok=True)
    atomic(MANIFEST, (json.dumps(manifest, indent=2) + '\n').encode(), 0o600)
    try:
        for name in OTHER_UNITS:
            if manifest['services'][name]['active']:
                ctl('stop', name)
        ctl('stop', UNIT)
        for name in OTHER_UNITS:
            ctl('disable', name, check=False)
        for p, (data, mode) in files.items():
            atomic(p, data, mode)
        variables = [k for k in ['WAYLAND_DISPLAY', 'DISPLAY', 'XAUTHORITY', 'XDG_SESSION_TYPE'] if os.environ.get(k)]
        if variables:
            ctl('import-environment', *variables)
        ctl('daemon-reload')
        ctl('enable', UNIT)
        ctl('start', UNIT)
        time.sleep(2)
        ctl('is-active', '--quiet', UNIT)
        effective = ctl('show', UNIT, '-p', 'ExecStart', '--value').stdout
        if str(HELPER) not in effective or '--monitor' not in effective:
            raise RuntimeError('Another service override took precedence. Previous configuration will be restored.')
    except BaseException:
        ctl('stop', UNIT, check=False)
        restore_files(manifest)
        restore_services(manifest)
        MANIFEST.unlink(missing_ok=True)
        raise
    run(['kbuildsycoca6'], check=False) if shutil.which('kbuildsycoca6') else None
    print(f'INSTALLED: on-demand Intel hardware camera through {device}.')
    print('The virtual camera may still be called Camera Relay in Brave. The relay now uses the Intel pipeline.')
    print('Reopen Brave. Select Camera Relay in Brave AND the call app. Normal Kamoso uses this device too.')
    print('Close any old Camera Relay tray app. Its autostart is hidden; do not use its manual Start button.')
    print('Keep Camera Relay monitor, v4l2loopback, Intel libraries, firmware and PSYS driver installed.')
    print('Next: run this script with --verify. Reboot, resume, privacy and update checks remain pending.')


def remove():
    manifest = json.loads(MANIFEST.read_text())
    for name, expected in manifest['after'].items():
        p = Path(name)
        if p.is_symlink() or not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != expected:
            raise RuntimeError('A managed file changed; rollback stopped to preserve edits: ' + name)
    ctl('stop', UNIT, check=False)
    restore_files(manifest)
    restore_services(manifest)
    MANIFEST.unlink()
    run(['kbuildsycoca6'], check=False) if shutil.which('kbuildsycoca6') else None
    print('V10 removed. Previous camera files and service states restored. No drivers or firmware removed.')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    for name in ['install', 'verify', 'remove', 'status', 'monitor', 'capture', 'kamoso']:
        group.add_argument('--' + name, action='store_true')
    parser.add_argument('--device')
    args = parser.parse_args()
    if os.geteuid() == 0:
        raise RuntimeError('Run as your normal Plasma user, without sudo.')
    if not RUNTIME.is_dir():
        raise RuntimeError('Run inside your Plasma session.')
    if args.install or args.remove:
        lock = open(RUNTIME / 'galaxybook-camera-v10-install.lock', 'w')
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if args.install:
        install(args.device)
    elif args.remove:
        remove()
    elif args.verify:
        verify()
    elif args.monitor:
        monitor()
    elif args.capture:
        capture()
    elif args.kamoso:
        kamoso()
    else:
        print(ctl('status', UNIT, '--no-pager', '-l', check=False).stdout)
        print('Intel capture processes:', active_pipeline() or 'none (idle)')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, ValueError, sp.SubprocessError) as exc:
        print('ERROR:', exc, file=sys.stderr)
        sys.exit(1)
