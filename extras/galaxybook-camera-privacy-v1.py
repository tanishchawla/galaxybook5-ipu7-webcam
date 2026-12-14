#!/usr/bin/env python3
"""Connect Samsung's camera-cover switch to the OV02E10 sensor.
Install: python3 galaxybook-camera-privacy-v1.py
Status: python3 galaxybook-camera-privacy-v1.py --status
Remove: python3 galaxybook-camera-privacy-v1.py --remove
Camera only: this helper does not mute microphones. No driver/firmware build.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time

VERSION = 1
UNIT = 'galaxybook-camera-privacy-v1.service'
HELPER = Path('/usr/local/libexec/galaxybook-camera-privacy-v1.py')
UNIT_FILE = Path('/etc/systemd/system') / UNIT
MANIFEST = Path('/var/lib/galaxybook-camera-privacy-v1/install.json')
RUNTIME = Path('/run/galaxybook-camera-privacy-v1')
STATE = RUNTIME / 'state.json'
DEVICE = 'i2c-OVTI02E1:00'
SENSOR = Path('/sys/bus/i2c/devices') / DEVICE
DRIVER = Path('/sys/bus/i2c/drivers/ov02e10')
INPUT_NAME = 'Samsung Galaxy Book Camera Lens Cover'
EVENT = struct.Struct('llHHi')
STOP = False


def run(args, required=True, timeout=25):
    p = subprocess.run(args, text=True, capture_output=True, timeout=timeout)
    if required and p.returncode:
        raise RuntimeError(' '.join(args[:3])+': '+(p.stderr or p.stdout).strip()[-1500:])
    return p


def atomic(path, data, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix='.gb-camera-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        os.chmod(temp, mode)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def driver_bound():
    link = SENSOR / 'driver'
    if link.is_symlink():
        if link.resolve() != DRIVER:
            raise RuntimeError('Unexpected sensor driver: '+str(link.resolve()))
        return True
    return False


def relay(uid, action):
    account = pwd.getpwuid(uid)
    if not Path(f'/run/user/{uid}/bus').exists():
        return None
    return run(['runuser', '-u', account.pw_name, '--', '/usr/bin/env',
                f'XDG_RUNTIME_DIR=/run/user/{uid}',
                f'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus',
                '/usr/bin/systemctl', '--user', action, 'camera-relay.service'], required=False)


def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {'owned': False, 'restart_relay': False}


def save_state(state):
    atomic(STATE, (json.dumps(state)+'\n').encode())


def apply_closed(closed, uid):
    """Reconcile actual binding, preserving ownership across service restarts."""
    if not SENSOR.exists():
        raise RuntimeError('OV02E10 I2C device is missing; no other device will be changed.')
    state = load_state()
    bound = driver_bound()
    if closed:
        if bound:
            active = relay(uid, 'is-active')
            state['restart_relay'] = state['restart_relay'] or bool(active and active.returncode == 0)
            # Write ownership before detachment so a crash can be recovered.
            state['owned'] = True
            save_state(state)
            try:
                result = relay(uid, 'stop')
                if result is not None and result.returncode:
                    print('WARNING: relay stop failed; detaching sensor to enforce block.', flush=True)
            except (OSError, subprocess.TimeoutExpired):
                print('WARNING: relay stop unavailable; detaching sensor to enforce block.', flush=True)
            (DRIVER / 'unbind').write_text(DEVICE)
            if driver_bound():
                raise RuntimeError('Sensor remained attached; privacy block NOT confirmed.')
            print('CLOSED: OV02E10 detached. Microphones unchanged.', flush=True)
    else:
        if state['owned']:
            if not bound:
                (DRIVER / 'bind').write_text(DEVICE)
                if not driver_bound():
                    raise RuntimeError('Sensor reattachment failed.')
            # Preserve restart intent until the user session is available.
            if state['restart_relay']:
                p = relay(uid, 'start')
                if p is None or p.returncode:
                    return
            state = {'owned': False, 'restart_relay': False}
            save_state(state)
            print('OPEN: OV02E10 attached; prior relay state restored.', flush=True)


def switch_state(fd):
    bits = bytearray(8)
    # EVIOCGSW(8): Linux x86 ioctl, eight bytes of switch-state bits.
    fcntl.ioctl(fd, (2 << 30) | (8 << 16) | (ord('E') << 8) | 0x1b, bits, True)
    return bool(bits[9 // 8] & (1 << (9 % 8)))


def find_input():
    for entry in sorted(Path('/sys/class/input').glob('event*')):
        try:
            if (entry / 'device/name').read_text().strip() == INPUT_NAME:
                return Path('/dev/input') / entry.name
        except OSError:
            continue
    return None


def watch(uid):
    def stop(*_):
        global STOP
        STOP = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print('Watching Samsung camera-cover switch; event numbers are discovered automatically.', flush=True)
    fd = None
    current = None
    carry = b''
    try:
        while not STOP:
            try:
                device = find_input()
                if device is None:
                    time.sleep(1)
                    continue
                if fd is None or device != current:
                    if fd is not None:
                        os.close(fd)
                    fd = os.open(device, os.O_RDONLY | os.O_NONBLOCK)
                    current, carry = device, b''
                    print('Input:', device, flush=True)
                # Re-read state after startup/resume; never toggle blindly.
                closed = switch_state(fd)
                apply_closed(closed, uid)
                atomic(RUNTIME / 'health.json', json.dumps({'pid': os.getpid(), 'closed': closed,
                       'bound': driver_bound(), 'time': time.time()}).encode())
                ready, _, _ = select.select([fd], [], [], 1)
                if ready:
                    chunk = os.read(fd, EVENT.size * 64)
                    if not chunk:
                        raise OSError('Input device disconnected')
                    carry += chunk
                    while len(carry) >= EVENT.size:
                        _, _, kind, code, value = EVENT.unpack(carry[:EVENT.size])
                        carry = carry[EVENT.size:]
                        if kind == 5 and code == 9:
                            # Reconcile current state after queued events to avoid stale toggles.
                            apply_closed(switch_state(fd), uid)
                        elif kind == 0 and code == 3:  # SYN_DROPPED
                            apply_closed(switch_state(fd), uid)
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
                print('ERROR:', str(e), flush=True)
                if fd is not None:
                    os.close(fd)
                    fd = None
                time.sleep(1)
    finally:
        if fd is not None:
            os.close(fd)
        # Do not reopen the camera merely because this service exits.
        print('Listener stopped; sensor state retained. --remove restores owned blocks.', flush=True)


def service_text(uid):
    return f'''[Unit]
Description=GalaxyBook camera privacy switch v1
After=systemd-udevd.service

[Service]
Type=simple
ExecStart=/usr/bin/python3 {HELPER} --watch --uid {uid}
Restart=on-failure
RestartSec=2
RuntimeDirectory=galaxybook-camera-privacy-v1
RuntimeDirectoryMode=0700
RuntimeDirectoryPreserve=yes
UMask=0077
NoNewPrivileges=yes
ProtectSystem=full
ProtectHome=read-only
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
'''


def verify_install(record):
    for name, expected in record['hashes'].items():
        p = Path(name)
        if p.is_symlink() or not p.is_file() or digest(p.read_bytes()) != expected:
            raise RuntimeError('Managed file changed; stopped: '+name)


def install(uid):
    if Path('/sys/class/dmi/id/product_name').read_text().strip() != '960QHA':
        raise RuntimeError('This version targets the tested Samsung 960QHA only.')
    if not SENSOR.exists() or not DRIVER.exists():
        raise RuntimeError('Expected OV02E10 device/driver not present.')
    if find_input() is None:
        raise RuntimeError('Samsung camera-cover input device not found.')
    if not shutil.which('runuser'):
        raise RuntimeError('runuser is required.')
    fd = os.open(find_input(), os.O_RDONLY | os.O_NONBLOCK)
    try:
        closed = switch_state(fd)
    finally:
        os.close(fd)
    if MANIFEST.exists():
        record = json.loads(MANIFEST.read_text())
        if record['uid'] != uid:
            raise RuntimeError('Existing installation belongs to another user.')
        verify_install(record)
        run(['systemctl', 'enable', '--now', UNIT])
        print('Version 1 already installed. Current cover state:', 'CLOSED' if closed else 'OPEN')
        return
    driver_bound()  # refuse unexpected replacement drivers
    files = {HELPER: Path(__file__).read_bytes(), UNIT_FILE: service_text(uid).encode()}
    for p in files:
        if p.exists() or p.is_symlink():
            raise RuntimeError('Existing unmanaged file will not be overwritten: '+str(p))
    record = {'uid': uid, 'hashes': {str(p): digest(data) for p, data in files.items()}}
    atomic(MANIFEST, json.dumps(record, indent=2).encode())
    try:
        for p, data in files.items():
            atomic(p, data, 0o644)
        run(['systemctl', 'daemon-reload'])
        run(['systemctl', 'enable', '--now', UNIT])
        run(['systemctl', 'is-active', '--quiet', UNIT])
        deadline = time.monotonic() + 6
        while True:
            try:
                health = json.loads((RUNTIME / 'health.json').read_text())
                if time.time() - health['time'] < 3 and health['bound'] == (not health['closed']):
                    break
            except (OSError, ValueError, KeyError):
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError('Listener did not confirm switch/sensor state; rolling back installation.')
            time.sleep(0.2)
    except Exception:
        run(['systemctl', 'disable', '--now', UNIT], required=False)
        apply_closed(False, uid)
        for p in files:
            p.unlink(missing_ok=True)
        MANIFEST.unlink(missing_ok=True)
        run(['systemctl', 'daemon-reload'], required=False)
        raise
    print('INSTALLED: camera-cover listener enabled at boot.')
    print('Current switch:', 'CLOSED — sensor will be detached' if closed else 'OPEN — sensor remains available')
    print('Actual Fn+F11, active-call, reboot and suspend/resume checks are still pending.')
    print('Camera only. Microphones and existing tuning are unchanged.')


def remove():
    if not MANIFEST.exists():
        print('No version 1 installation found.')
        return
    record = json.loads(MANIFEST.read_text())
    verify_install(record)
    run(['systemctl', 'disable', '--now', UNIT])
    apply_closed(False, record['uid'])
    for name in record['hashes']:
        Path(name).unlink()
    MANIFEST.unlink()
    run(['systemctl', 'daemon-reload'])
    print('Removed listener and restored any sensor detachment owned by it.')


def status():
    print(run(['systemctl', 'status', UNIT, '--no-pager', '-l'], required=False).stdout)
    print('Sensor:', 'ATTACHED' if driver_bound() else 'DETACHED')
    print(run(['journalctl', '-b', '-u', UNIT, '--no-pager', '-n', '15'], required=False).stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--remove', action='store_true')
    mode.add_argument('--status', action='store_true')
    mode.add_argument('--watch', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--uid', type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if os.geteuid() != 0:
        extra = ['--remove'] if args.remove else ['--status'] if args.status else []
        if args.watch:
            raise RuntimeError('The listener must be launched by its root service.')
        raise SystemExit(subprocess.call(['sudo', '/usr/bin/python3', str(Path(__file__).resolve()),
                                         '--uid', str(os.getuid())] + extra))
    if args.remove:
        remove()
    elif args.status:
        status()
    else:
        uid = args.uid if args.uid is not None else int(os.environ.get('SUDO_UID', '-1'))
        if uid < 1000:
            raise RuntimeError('Run from the desktop user account, without sudo.')
        pwd.getpwuid(uid)
        if args.watch:
            watch(uid)
        else:
            install(uid)


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
        print('STOPPED:', str(e), file=sys.stderr)
        raise SystemExit(1)
