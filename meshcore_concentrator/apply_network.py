#!/usr/bin/env python3
"""Helper root: aplica setarile de retea cerute din pagina web, cu revenire automata
daca nu sunt confirmate din pagina in TIMEOUT secunde."""
import json, os, shutil, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from net_rules import validate_net

STATE = '/var/lib/private/meshcore-chat'
REQ = os.path.join(STATE, 'network-request.json')
CONFIRM = os.path.join(STATE, 'network-confirm.json')
STATUS = os.path.join(STATE, 'network-status.json')
CURRENT = os.path.join(STATE, 'network.json')
NETPLAN = '/etc/netplan/10-dhcp-all-interfaces.yaml'
BACKUP = '/root/netplan-before-web.yaml'
TIMEOUT = 120


def status(**kw):
    kw['t'] = time.time()
    tmp = STATUS + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(kw, f)
    os.chmod(tmp, 0o644)
    os.replace(tmp, STATUS)


def render(n):
    eth = ['      match:', '        name: "e*"', '      ipv6-privacy: yes']
    if n['mode'] == 'static':
        eth += ['      dhcp4: no', '      dhcp6: no']
    else:
        eth += ['      dhcp4: yes', '      dhcp6: yes']
    if n['mode'] != 'dhcp':
        eth.append(f"      addresses: [{n['address']}/{n['prefix']}]")
        if n['gateway']:
            eth += ['      routes:', '        - to: default', f"          via: {n['gateway']}"]
        if n['dns']:
            eth += ['      nameservers:', f"        addresses: [{', '.join(n['dns'])}]"]
    other = lambda name: [f'    {name}:', '      match:', f'        name: "{name.split("-")[1]}*"',
                          '      dhcp4: yes', '      dhcp6: yes', '      ipv6-privacy: yes']
    lines = ['# generat de pagina MeshCore chat (apply_network.py)', 'network:', '  version: 2',
             '  renderer: networkd', '  ethernets:', '    all-eth-interfaces:'] + eth \
        + other('all-lan') + other('all-wan')
    return '\n'.join(lines) + '\n'


def apply_file(text):
    tmp = NETPLAN + '.tmp'
    with open(tmp, 'w') as f:
        f.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, NETPLAN)
    subprocess.run(['netplan', 'generate'], check=True)
    subprocess.run(['netplan', 'apply'], check=True)


def main():
    try:
        with open(REQ) as f:
            req = json.load(f)
    except (FileNotFoundError, ValueError):
        return
    rid = str(req.get('id', ''))[:40]
    n, err = validate_net(req.get('net'))
    if err:
        status(state='error', id=rid, error=err)
        return
    shutil.copy2(NETPLAN, BACKUP)
    try:
        os.remove(CONFIRM)
    except FileNotFoundError:
        pass
    try:
        apply_file(render(n))
    except (subprocess.CalledProcessError, OSError) as e:
        shutil.copy2(BACKUP, NETPLAN)
        subprocess.run(['netplan', 'apply'])
        status(state='error', id=rid, error=f'netplan a esuat: {e}')
        return
    deadline = time.time() + TIMEOUT
    status(state='pending', id=rid, deadline=deadline, net=n)
    while time.time() < deadline:
        try:
            with open(CONFIRM) as f:
                if str(json.load(f).get('id')) == rid:
                    with open(CURRENT + '.tmp', 'w') as g:
                        json.dump(n, g)
                    os.chmod(CURRENT + '.tmp', 0o644)
                    os.replace(CURRENT + '.tmp', CURRENT)
                    status(state='confirmed', id=rid, net=n)
                    return
        except (FileNotFoundError, ValueError):
            pass
        time.sleep(1)
    shutil.copy2(BACKUP, NETPLAN)
    subprocess.run(['netplan', 'generate'])
    subprocess.run(['netplan', 'apply'])
    status(state='reverted', id=rid, error='neconfirmat in 2 minute, am revenit la setarile vechi')


if __name__ == '__main__':
    main()
