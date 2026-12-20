#!/usr/bin/env python3
"""Prepare the exact cap-only prefix under current paused Native custody."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path

import apply_foo_normal_release as installer
from render_foo_dynamic_release import render_uif_cap, bind_workflow_pin


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    n=installer.native_helper()
    baseline=installer.capture(n)
    targets=installer.fixed_targets(n)
    before={name:n.read(path,root=True) for name,path in targets.items()}
    after={}
    after['workflow']=render_uif_cap(before['workflow'])
    after['launcher']=bind_workflow_pin(before['launcher'],before['workflow'],after['workflow'],str(targets['workflow']))
    selected=json.loads(before['selector']);selected['launcher_sha256']=installer.digest(after['launcher'])
    after['selector']=json.dumps(selected,sort_keys=True,separators=(',',':')).encode()
    manifest={'schema':'uif.foo-normal-bootstrap/1','mode':'cap-only','configuration_only':True,
              'uif_max_concurrent':1,'services_restarted':['stokowski-foo.service'],
              'services_preserved':list(installer.AUXILIARY_UNITS),'files':[]}
    for name,path in targets.items():
        manifest['files'].append({'name':name,'target':str(path),'before_sha256':installer.digest(before[name]),
                                 'after_sha256':installer.digest(after[name]),'metadata':n.metadata(path)})
    rows=[(row,targets[row['name']],before[row['name']],after[row['name']]) for row in manifest['files']]
    installer.verify_cap_pair(n,rows)
    args.output.mkdir(mode=0o700)
    for side,bodies in (('forward',after),('rollback',before)):
        (args.output/side).mkdir(mode=0o700)
        for name,raw in bodies.items():
            fd=os.open(args.output/side/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as stream:stream.write(raw)
    for name,value in (('manifest.json',manifest),('baseline.json',baseline)):
        fd=os.open(args.output/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as stream:stream.write(installer.canonical(value))
    print(json.dumps({'status':'staged-cap-only-not-installed','manifest_sha256':installer.digest((args.output/'manifest.json').read_bytes()),
                      'baseline_sha256':installer.digest((args.output/'baseline.json').read_bytes()),'output':str(args.output)}))


if __name__=='__main__':main()
