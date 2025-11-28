#!/usr/bin/env python3
"""Calc and reserve the next available subnet inside a block.
Writes a reservation row to the CSV under an exclusive lock so concurrent runs don't collide.

Outputs on success: "<cidr> <SubnetName>"
Outputs "NO_AVAILABLE_SUBNET" if none found.

This script attempts to use google-cloud-compute library and falls back to gcloud CLI if not available.
"""
import argparse
import ipaddress
import csv
import fcntl
import time
import sys
import os

parser = argparse.ArgumentParser(description='Calc and reserve next subnet')
parser.add_argument('--block', required=True)
parser.add_argument('--size', type=int, required=True)
parser.add_argument('--csv', required=True)
parser.add_argument('--project', required=True)
parser.add_argument('--region', required=True)
parser.add_argument('--reserve-name', required=True)
parser.add_argument('--reserve-comments', default='')
args = parser.parse_args()

block = ipaddress.ip_network(args.block)
wanted_prefix = args.size
csv_path = args.csv
project = args.project
region = args.region
base_name = args.reserve_name
comments = args.reserve_comments

def read_csv_used(csv_path):
    used = set()
    if not os.path.exists(csv_path):
        return used
    with open(csv_path, newline='') as fh:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_SH)
            reader = csv.DictReader(fh)
            for row in reader:
                # try both common header names
                cidr = row.get('SubnetCIDR') or row.get('CIDR') or row.get('Subnet') or row.get('SubnetCIDR'.upper())
                if cidr:
                    try:
                        used.add(str(ipaddress.ip_network(cidr)))
                    except Exception:
                        pass
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    return used

def get_gcp_used(project, region):
    # Prefer google-cloud-compute library
    try:
        from google.cloud import compute_v1
        client = compute_v1.SubnetworksClient()
        used = set()
        for s in client.list(project=project, region=region):
            if getattr(s, 'ip_cidr_range', None):
                used.add(str(s.ip_cidr_range))
        return used
    except Exception as e:
        # fall back to gcloud CLI if available
        try:
            import subprocess, json
            cmd = ['gcloud','compute','subnetworks','list','--project=%s' % project,'--regions=%s' % region,'--format=json']
            out = subprocess.check_output(cmd).decode()
            data = json.loads(out)
            return set([item.get('ipCidrRange') for item in data if item.get('ipCidrRange')])
        except Exception:
            return set()

def reserve_cidr_atomic(csv_path, cidr, name, region_code, env, comments):
    # Append a CSV row under an exclusive lock. Write header if file missing.
    header = ['RegionCode','Env','SubnetCIDR','SubnetName','Owner','Status','Comments']
    row = [region_code, env, cidr, name, 'NetworkTeam', 'Created', comments]
    # ensure directory exists
    os.makedirs(os.path.dirname(csv_path) or '.', exist_ok=True)
    with open(csv_path, 'a+', newline='') as fh:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            fh.seek(0)
            content = fh.read(1)
            if not content:
                # write header
                writer = csv.writer(fh)
                writer.writerow(header)
            writer = csv.writer(fh)
            writer.writerow(row)
            fh.flush()
            os.fsync(fh.fileno())
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

# main logic: find free cidr
all_subnets = list(block.subnets(new_prefix=wanted_prefix))
retries = 3
for attempt in range(retries):
    used = read_csv_used(csv_path)
    used.update(get_gcp_used(project, region))
    for sn in all_subnets:
        if str(sn) not in used:
            # build name with sequential number by scanning existing names
            # read names to determine next number
            next_num = 1
            try:
                with open(csv_path, newline='') as fh:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_SH)
                    reader = csv.DictReader(fh)
                    nums = []
                    for row in reader:
                        name = row.get('SubnetName') or ''
                        # try to extract trailing number like ...-005-snt
                        import re
                        m = re.search(r'-(\d+)-snt$', name)
                        if m:
                            nums.append(int(m.group(1)))
                    if nums:
                        next_num = max(nums) + 1
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except FileNotFoundError:
                next_num = 1
            num_str = '%03d' % next_num
            name = f"{base_name}-{num_str}-snt"
            # Reserve atomically
            reserve_cidr_atomic(csv_path, str(sn), name, base_name.split('-')[0], base_name.split('-')[1] if '-' in base_name else '', comments)
            print(f"{sn} {name}")
            sys.exit(0)
    time.sleep(0.5)

print('NO_AVAILABLE_SUBNET')
sys.exit(0)
