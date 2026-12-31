"""Discover reachable LAN adapters without choosing a virtual adapter by IP order."""
import base64
import hashlib
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

PRIVATE_V4=tuple(ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
VIRTUAL=re.compile(r'vpn|tailscale|zerotier|wireguard|wintun|(?:^|[\s_-])tap(?:$|[\s_-])|(?:^|[\s_-])tun(?:$|[\s_-])|hyper-v|vethernet|virtualbox|vmware|docker|wsl|loopback|virtual',re.I)

def valid_ip(value):
    try:
        addr=ipaddress.IPv4Address(value)
        return not (addr.is_loopback or addr.is_link_local or addr.is_unspecified or addr.is_multicast or addr.is_reserved)
    except (ValueError,TypeError):
        return False

def private_ip(value):
    return any(ipaddress.IPv4Address(value) in n for n in PRIVATE_V4)

def rank_networks(records,route_ip=None):
    """Prefer real ethernet/Wi-Fi with a gateway over VPN/WSL and other adapters."""
    ranked=[]
    for r in records:
        ip=r.get('ip','')
        if not valid_ip(ip):continue
        physical=bool(r.get('physical'))
        gateway=bool(r.get('gateway'))
        virtual=bool(VIRTUAL.search(str(r.get('label',''))+' '+str(r.get('description',''))))
        if physical and gateway: priority=0
        elif physical: priority=1
        elif gateway and not virtual: priority=2
        elif gateway and virtual: priority=4
        elif not virtual: priority=3
        else: priority=5
        try: metric=int(r.get('metric') or 99999)
        except (ValueError,TypeError):metric=99999
        # A physical default route is preferred even if a VPN owns the global route.
        score=(priority,not private_ip(ip),metric,ip!=route_ip,int(ipaddress.IPv4Address(ip)))
        ranked.append((score,{'ip':ip,'label':str(r.get('label') or 'Сеть'),'physical':physical,'gateway':gateway}))
    out=[];seen=set()
    for _,r in sorted(ranked,key=lambda p:p[0]):
        if r['ip'] not in seen:out.append(r);seen.add(r['ip'])
    return out

def encoded(command):
    return base64.b64encode(command.encode('utf-16-le')).decode('ascii')

def powershell(command,timeout=18):
    # Use the system Windows PowerShell, not a similarly named executable on PATH.
    executable=str(Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32'/'WindowsPowerShell'/'v1.0'/'powershell.exe')
    return subprocess.run([executable,'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',encoded(command)],
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),check=False)

WINDOWS_DISCOVERY=r"""
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false)
$adapters=@(Get-NetAdapter -IncludeHidden -ErrorAction SilentlyContinue)
$configs=@(Get-NetIPConfiguration -All -ErrorAction Stop)
$records=@(foreach($c in $configs){
  $a=$adapters | Where-Object {$_.ifIndex -eq $c.InterfaceIndex} | Select-Object -First 1
  if($null -eq $a -or $a.Status -ne 'Up'){continue}
  $gateway=@($c.IPv4DefaultGateway | Where-Object {$_.NextHop -and $_.NextHop -ne '0.0.0.0'}).Count -gt 0
  $metric=99999
  if($null -ne $c.NetIPv4Interface.InterfaceMetric){$metric=[int]$c.NetIPv4Interface.InterfaceMetric}
  foreach($ip in @($c.IPv4Address)){
    if($null -eq $ip -or -not $ip.IPAddress){continue}
    [PSCustomObject]@{ip=[string]$ip.IPAddress;label=[string]$a.Name;description=[string]$a.InterfaceDescription;physical=[bool]$a.HardwareInterface;gateway=[bool]$gateway;metric=$metric}
  }
})
ConvertTo-Json -InputObject $records -Compress -Depth 3
"""

def windows_networks():
    try:
        result=powershell(WINDOWS_DISCOVERY)
        if result.returncode==0:
            data=json.loads(result.stdout.decode('utf-8-sig',errors='replace'))
            return data if isinstance(data,list) else [data] if isinstance(data,dict) else []
    except (OSError,ValueError,subprocess.TimeoutExpired):pass
    return []

def discover_networks():
    route_ip=None; ips=set()
    try:
        # UDP connect selects the interface without transmitting any packets.
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
            sock.connect(('192.0.2.1',9))
            route_ip=sock.getsockname()[0];ips.add(route_ip)
    except OSError:pass
    try:
        for addr in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET):ips.add(addr[4][0])
    except OSError:pass
    records=windows_networks() if sys.platform=='win32' else []
    if records:
        known={r.get('ip') for r in records}
        # Unclassified addresses must never outrank the discovered adapters.
        ranked=rank_networks(records,route_ip)
        ranked.extend({'ip':ip,'label':'Дополнительный адрес','physical':False,'gateway':False} for ip in sorted(ips-known) if valid_ip(ip))
        return ranked
    # Fallback: first try the route-selected address, then other private addresses.
    return [{'ip':ip,'label':'Локальная сеть','physical':False,'gateway':ip==route_ip}
            for ip in sorted((i for i in ips if valid_ip(i)),key=lambda i:(i!=route_ip,not private_ip(i),int(ipaddress.IPv4Address(i))))]

def quote_ps(value):
    return "'"+str(value).replace("'","''")+"'"

def firewall_rule_name(exe,port):
    key=(str(exe).casefold()+'|'+str(port)).encode('utf-8')
    return 'Efir-LAN-'+hashlib.sha256(key).hexdigest()[:20]

def firewall_command(exe,port,name):
    # Exact executable and TCP port, on-link peers only. No router forwarding,
    # no disabling or modifying other applications' firewall rules.
    return ("$ErrorActionPreference='Stop'; "
            + "$existing=Get-NetFirewallRule -PolicyStore PersistentStore -Name "+quote_ps(name)+" -ErrorAction SilentlyContinue; "
            + "if($existing){Enable-NetFirewallRule -InputObject $existing -ErrorAction Stop | Out-Null} else {"
            + "New-NetFirewallRule -PolicyStore PersistentStore -Name "+quote_ps(name)
            + " -DisplayName 'Efir local game (LAN)' -Direction Inbound -Action Allow -Enabled True -Protocol TCP"
            + " -LocalPort "+str(int(port))+" -RemoteAddress LocalSubnet -Profile Any -Program "+quote_ps(exe)
            + " -EdgeTraversalPolicy Block -ErrorAction Stop | Out-Null}; exit 0")

def prepare_windows_firewall(exe,port):
    """Ask Windows for elevation once per executable/port. Return a UI status.
    Only called for interactive portable Windows launches, never headless tests.
    """
    name=firewall_rule_name(exe,port)
    # Reading rules is possible on many personal PCs; don't ask for elevation
    # again if the game's enabled rule already exists.
    try:
        status=powershell("$r=Get-NetFirewallRule -PolicyStore PersistentStore -Name "+quote_ps(name)+" -ErrorAction SilentlyContinue; if($r -and $r.Enabled -eq 'True'){exit 0}; exit 1",12)
        if status.returncode==0:return 'allowed'
    except (OSError,subprocess.TimeoutExpired):pass
    command=encoded(firewall_command(exe,port,name))
    outer=("$ErrorActionPreference='Stop'; try { "
           "$p=Start-Process -FilePath \"$PSHOME\\powershell.exe\" -ArgumentList "
           "'-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -EncodedCommand "+command+"' "
           "-Verb RunAs -WindowStyle Hidden -Wait -PassThru -ErrorAction Stop; exit $p.ExitCode "
           "} catch { exit 1 }")
    try:
        result=powershell(outer,120)
        return 'allowed' if result.returncode==0 else 'unconfirmed'
    except (OSError,subprocess.TimeoutExpired):return 'unconfirmed'
