"""Verify distinct post-auth layout against the actual Meson/Ninja graph."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess

EXPECTED={'dix/main.c','dix/dispatch.c','hw/xwayland/xwayland.c','os/connection.c','os/post_auth_bootstrap.c'}
MACRO='-DALLY_XSERVER_POST_AUTH_OBSERVATION_ONLY'
FORBIDDEN_MACRO='ALLY_XSERVER_PRIVATE_ACCEPT_INSPECTION_ONLY'
REQUIRED={'ally_post_auth_validate_arguments','ally_post_auth_validate_parsed','ally_post_auth_bootstrap',
          'ally_post_auth_drain','ally_post_auth_client_setup','ally_post_auth_owner_init',
          'ally_post_auth_owner_take','ally_post_auth_owner_revoke'}
FORBIDDEN={'ally_private_observation_validate_arguments','ally_private_observation_validate_parsed',
           'axb_child_init','ally_private_observation_init','ally_private_listener_snapshot','ally_private_peer_observer'}
MAX_BYTES=16<<20


def require(condition,reason):
    if not condition:raise ValueError(reason)


def graph_objects(build,raw):
    """Exact Ninja C_COMPILER outputs, not the compilation DB's self-report."""
    require(type(raw) is str and len(raw)<=MAX_BYTES,'invalid Ninja target graph extent')
    targets=set()
    for line in raw.splitlines():
        target,separator,rule=line.rpartition(': ')
        if not separator or rule!='c_COMPILER':continue
        obj=(build/target).resolve()
        require(obj.is_relative_to(build) and obj.suffix=='.o' and obj not in targets,
                'invalid or duplicate C Ninja object')
        targets.add(obj)
    require(bool(targets),'no C_COMPILER graph targets')
    return targets


def compile_objects(source,build,entries):
    require(type(entries) is list and bool(entries),'invalid compile database')
    objects={};selected={}
    for entry in entries:
        directory=Path(entry['directory']).resolve(strict=True)
        path=(directory/entry['file']).resolve(strict=True)
        if path.suffix!='.c':continue
        argv=entry.get('arguments') or shlex.split(entry['command'])
        require(type(argv) is list and all(type(x) is str for x in argv) and bool(argv), 'invalid C compiler argv')
        require(directory==build and (path.is_relative_to(source) or path.is_relative_to(build)) and
                argv.count('-c')==1 and argv.count('-o')==1 and
                argv.index('-c')+1<len(argv) and argv.index('-o')+1<len(argv),
                'wrong C compiler working directory or input/output switch')
        require((directory/argv[argv.index('-c')+1]).resolve(strict=True)==path,
                'C compiler source operand does not match database')
        obj=(directory/argv[argv.index('-o')+1]).resolve()
        require(obj.is_relative_to(build) and obj.suffix=='.o' and obj not in objects,
                'invalid or duplicate C compiler object')
        if 'output' in entry:
            require((directory/entry['output']).resolve()==obj,'C compiler output field mismatch')
        require(argv.count(MACRO)==1 and not any(x.startswith('@') or FORBIDDEN_MACRO in x or
                (MACRO[2:] in x and x!=MACRO) for x in argv),
                'exact post-auth layout macro absent, ambiguous or refusal profile selected')
        objects[obj]=path
        if path.is_relative_to(source) and str(path.relative_to(source)) in EXPECTED:
            name=str(path.relative_to(source))
            require(name not in selected,'duplicate required post-auth compiler command')
            with obj.open('rb') as stream:require(stream.read(4)==b'\x7fELF','missing required post-auth ELF object')
            selected[name]=obj
    require(set(selected)==EXPECTED,'missing required post-auth compile object')
    return objects


def verify(work):
    source=(work/'xwayland-26.1.0').resolve(strict=True);build=(work/'build').resolve(strict=True)
    with (build/'compile_commands.json').open('rb') as stream:data=stream.read(MAX_BYTES+1)
    require(0<len(data)<=MAX_BYTES,'invalid compile database extent')
    objects=compile_objects(source,build,json.loads(data))
    raw=subprocess.check_output(['ninja','-t','targets','all'],cwd=build,text=True,timeout=30)
    require(graph_objects(build,raw)==set(objects),'post-auth C layout Ninja/compiler argv target mismatch')
    print(f'PASS: exact distinct post-auth layout macro across {len(objects)} C compile commands and Ninja targets')
    binary=build/'hw/xwayland/Xwayland'
    output=subprocess.check_output(['nm','--defined-only',str(binary)],text=True,timeout=30)
    require(len(output)<=MAX_BYTES,'invalid linked symbol table extent')
    symbols={}
    for row in output.splitlines():
        parts=row.split()
        if len(parts)==3 and parts[1] in ('T','t'):symbols[parts[2]]=symbols.get(parts[2],0)+1
    require(all(symbols.get(name)==1 for name in REQUIRED) and not any(symbols.get(name) for name in FORBIDDEN),
            'exact post-auth linked symbols absent, ambiguous or refusal profile present')
    print('PASS: five actual post-auth ELF objects and eight exact linked symbols; refusal symbols absent')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--work',type=Path,required=True);args=parser.parse_args()
    try:verify(args.work.resolve(strict=True))
    except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError) as exc:
        # Only fixed verifier reason categories; subprocess output is not printed.
        raise SystemExit('HOLD: '+(str(exc) if type(exc) is ValueError and not isinstance(exc,json.JSONDecodeError) else 'post-auth compile/graph verification unavailable')) from None
