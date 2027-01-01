"""Neutral packaging fixtures; no Gamescope, vendor or game process runs."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import stage_developer_bundle as bundle

HOSTS=[Path(p) for p in ("/usr/lib/x86_64-linux-gnu","/usr/lib") if (Path(p)/"libc.so.6").is_file()]
# Same canonical directory should not be duplicated.
HOSTS=list(dict.fromkeys(p.resolve() for p in HOSTS))


def synthetic_patch_map(profile):
    patches={name:"a"*64 for name in bundle.patch_sequence(profile)}
    if profile=="0-9":patches[bundle.STAGE9]=bundle.STAGE9_SHA
    return patches


class Pure(unittest.TestCase):
    def test_existing_neutral_elf_readonly(self):
        # /usr/bin/true can itself be a distro-managed symlink. The neutral
        # fixture uses the actual canonical executable; production alias
        # rejection remains mandatory and is tested separately below.
        p=Path("/usr/bin/true").resolve(strict=True)
        meta=bundle.elf_metadata(p,True)
        self.assertEqual(meta["elf_type"],"ET_DYN")
        self.assertTrue(meta["df_1_pie"])
        self.assertIn("libc.so.6",meta["needed"])
        self.assertTrue(meta["build_id"])
        if HOSTS:
            records,hosts=bundle.closure(p.parent,[(p,True)],HOSTS)
            self.assertIn(p,records)
            self.assertIn("libc.so.6",hosts)
    def test_exact_stage9_profile_and_overlay_pin(self):
        self.assertEqual(len(bundle.patch_sequence("0-7")),8)
        self.assertEqual(bundle.patch_sequence("0-8"),bundle.PATCHES+(bundle.STAGE8,))
        self.assertEqual(bundle.patch_sequence("0-9"),bundle.PATCHES+(bundle.STAGE8,bundle.STAGE9))
        # Actual tracked patch bytes, not a synthetic version-string claim.
        overlay=Path(__file__).resolve().parent/bundle.STAGE9
        self.assertEqual(bundle.digest(overlay)[0],bundle.STAGE9_SHA)
        bundle.check_stage_patch(bundle.STAGE9,bundle.STAGE9_SHA)
        with self.assertRaises(ValueError):bundle.check_stage_patch(bundle.STAGE9,"0"*64)
        with self.assertRaises(ValueError):bundle.patch_sequence("0-10")
    def test_manifest_patch_set_profile_binding(self):
        for profile in bundle.PROFILES:
            good=synthetic_patch_map(profile)
            # JSON sort order is not the ordered compile log.
            bundle.verify_patch_manifest(profile,dict(reversed(list(good.items()))))
            missing=good.copy();missing.pop(bundle.PATCHES[0])
            extra={**good,"gamescope-stage10-unqualified.patch":"b"*64}
            bad={**good,bundle.PATCHES[0]:"NOT_SHA"}
            for invalid in (missing,extra,bad,[*good]):
                with self.assertRaises(ValueError):bundle.verify_patch_manifest(profile,invalid)
        for profile in ("0-7","0-8"):
            with self.assertRaises(ValueError):bundle.verify_patch_manifest(profile,synthetic_patch_map("0-9"))
        with self.assertRaises(ValueError):bundle.verify_patch_manifest("0-9",synthetic_patch_map("0-8"))
    def test_relative_path_and_rpath_guard(self):
        for p in ("","/usr/bin/gamescope","../etc","a/../b","a//b","a\\b"):
            with self.assertRaises(ValueError):bundle.safe_rel(p)
        root=Path("/usr/bin")
        for rpath in ("/usr/lib","$ORIGIN/../lib","",":$ORIGIN","$LIB"):
            with self.assertRaises((ValueError,OSError)):
                bundle.local_dirs(root/"true",root,{"runpath":rpath,"rpath":None})
        self.assertEqual(bundle.local_dirs(root/"true",root,{"runpath":"$ORIGIN","rpath":None}),[root.resolve()])


def write(p,data):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_bytes(data)
    return p


def local_git(root,*args):
    return subprocess.run(["git","-C",str(root),*args],check=True,capture_output=True,timeout=10).stdout


def init(root):
    root.mkdir()
    local_git(root,"init","-q")
    local_git(root,"config","user.name","Synthetic fixture")
    local_git(root,"config","user.email","fixture@example.invalid")


class Local(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()

    def test_subtree_untracked_files_rejected(self):
        subtree=self.root/"subtree";init(subtree)
        write(subtree/"source.c",b"fixture\n")
        local_git(subtree,"add",".");local_git(subtree,"commit","-qm","fixture")
        pin=bundle.revision(subtree)
        self.assertTrue(bundle.checked_subtree(subtree,pin))
        extra=write(subtree/"unexpected.c",b"unexpected\n")
        with self.assertRaises(ValueError):bundle.checked_subtree(subtree,pin)
        extra.unlink()
        overlay=write(subtree/"meson.build",b"trusted overlay fixture\n")
        self.assertTrue(bundle.checked_subtree(subtree,pin,("meson.build",)))
        overlay.unlink()
    def test_directory_alias_and_initial_executable_symlink_rejected(self):
        build=self.root/"build";src=build/"src";real=build/"subprojects"/"real"
        src.mkdir(parents=True);real.mkdir(parents=True)
        (src/"alias").symlink_to(real,target_is_directory=True)
        for rpath in ("$ORIGIN/alias","$ORIGIN/alias/../real"):
            with self.assertRaises(ValueError):
                bundle.local_dirs(src/"game",build,{"runpath":rpath,"rpath":None})
        self.assertEqual(bundle.local_dirs(src/"game",build,{"runpath":"$ORIGIN/../subprojects/real","rpath":None}),[real])
        shutil.copyfile("/usr/bin/true",src/"real")
        (src/"game").symlink_to(src/"real")
        with self.assertRaises(ValueError):bundle.closure(build,[(src/"game",True)],HOSTS)
    def test_exact_patched_source_replay_no_source_index_changes(self):
        source=self.root/"source";ally=self.root/"ally";private=self.root/"private"
        init(source);init(ally);private.mkdir()
        tracked=write(source/"source.c",b"old\n")
        local_git(source,"add","source.c");local_git(source,"commit","-qm","base")
        upstream=bundle.revision(source)
        tracked.write_bytes(b"new\n")
        patchbytes=local_git(source,"diff")
        name="gamescope-stage0-fixture.patch"
        patchfile=write(ally/"tools/gamescope-integration"/name,patchbytes)
        local_git(ally,"add",".");local_git(ally,"commit","-qm","patch")
        expected=bundle.revision(ally)
        log=f"Ally-FG commit: {expected}\nGamescope commit: {upstream}\n{bundle.digest(patchfile)[0]}  {patchfile}\nPASS: full pinned Gamescope no-VR source compile only. No installation or runtime qualification.\n"
        index_before=bundle.digest(source/".git/index")
        with patch.object(bundle,"UPSTREAM",upstream),patch.object(bundle,"PATCHES",(name,)),patch.object(bundle,"SUBMODULES",{}),patch.object(bundle,"WRAPS",{}):
            result=bundle.check_patched_source(source,ally,private,expected,log,"0-7")
            self.assertEqual(result,({name:bundle.digest(patchfile)[0]},{"source.c":bundle.digest(tracked)[0]}))
            self.assertEqual(bundle.digest(source/".git/index"),index_before)
            self.assertEqual(tracked.read_bytes(),b"new\n")
            tracked.write_bytes(b"tampered\n")
            private2=self.root/"private2";private2.mkdir()
            with self.assertRaises(ValueError):bundle.check_patched_source(source,ally,private2,expected,log,"0-7")
            private3=self.root/"private3";private3.mkdir()
            with self.assertRaises(ValueError):bundle.check_patched_source(source,ally,private3,expected,log,"0-8")

    @unittest.skipUnless(HOSTS and shutil.which("cc"),"requires local C compiler and host libc")
    def test_real_local_elf_closure_and_no_host_copy(self):
        build=self.root/"build";src=build/"src";lib=build/"subprojects/demo"
        src.mkdir(parents=True);lib.mkdir(parents=True)
        a=write(self.root/"lib.c",b"int identity(void){return 17;}\n")
        b=write(self.root/"main.c",b"extern int identity(void); int main(void){return identity()!=17;}\n")
        so=lib/"liballyfixture.so.1"
        subprocess.run(["cc","-shared","-fPIC","-Wl,-soname,liballyfixture.so.1",str(a),"-o",str(so)],check=True,timeout=15)
        main=src/"gamescope"
        subprocess.run(["cc","-fPIE","-pie",str(b),str(so),"-Wl,-rpath,$ORIGIN/../subprojects/demo","-o",str(main)],check=True,timeout=15)
        records,hosts=bundle.closure(build,[(main,True)],HOSTS)
        self.assertEqual(set(records),{main,so})
        self.assertEqual(records[main][2]["liballyfixture.so.1"],"runtime/subprojects/demo/liballyfixture.so.1")
        self.assertIn("libc.so.6",hosts)
        so.unlink()
        with self.assertRaises(ValueError):bundle.closure(build,[(main,True)],HOSTS)

    def test_stage_verify_atomic_publish_and_no_overwrite(self):
        staging=self.root/"staging";staging.mkdir(mode=0o700);staging.chmod(0o700)
        stage=bundle.Stage(staging)
        stage.add("runtime/src/gamescope-allyfg",source=Path("/usr/bin/true"),executable=True)
        stage.add("share/gamescope/scripts/synthetic.lua",data=b"neutral\n")
        record={"format":"allyfg.gamescope.developer-bundle.v1","stage_profile":"0-7","files":stage.files,"patches":synthetic_patch_map("0-7")}
        record.update({x:False for x in ("binary_source_attestation","loader_resolution_verified","runtime_verified","model_inference_verified","hardware_verified","installed","activated")})
        write(staging/"manifest.json",json.dumps(record).encode()).chmod(0o600)
        bundle.verify(staging)
        self.assertEqual(stat.S_IMODE((staging/"runtime/src/gamescope-allyfg").stat().st_mode),0o700)
        target=self.root/"output";target.mkdir();sentinel=write(target/"keep",b"unchanged")
        with self.assertRaises(OSError):bundle.publish(staging,target)
        self.assertEqual(sentinel.read_bytes(),b"unchanged")
        self.assertTrue(staging.is_dir())
        output=self.root/"new";bundle.publish(staging,output)
        self.assertFalse(staging.exists());bundle.verify(output)
        (output/"share/gamescope/scripts/synthetic.lua").write_bytes(b"tampered\n")
        with self.assertRaises(ValueError):bundle.verify(output)

    def test_bundle_private_root_manifest_dirs_and_exact_directory_set(self):
        root=self.root/"bundle";root.mkdir(mode=0o700);root.chmod(0o700)
        stage=bundle.Stage(root)
        stage.add("runtime/src/neutral",data=b"synthetic\n")
        record={"format":"allyfg.gamescope.developer-bundle.v1","stage_profile":"0-7","files":stage.files,"patches":synthetic_patch_map("0-7")}
        record.update({x:False for x in ("binary_source_attestation","loader_resolution_verified","runtime_verified","model_inference_verified","hardware_verified","installed","activated")})
        manifest=write(root/"manifest.json",json.dumps(record).encode());manifest.chmod(0o600)
        # Set known-valid fixture baseline even against the previous stager,
        # so the negative mode checks independently reproduce its old gap.
        (root/"runtime").chmod(0o700);(root/"runtime/src").chmod(0o700)
        bundle.verify(root)
        with patch.object(bundle.os,"getuid",return_value=os.getuid()+1):
            with self.assertRaises(ValueError):bundle.verify(root)
        for p,mode,restore in ((root,0o755,0o700),(root/"runtime",0o755,0o700),
                               (manifest,0o644,0o600),(root/"runtime/src/neutral",0o644,0o600)):
            p.chmod(mode)
            with self.assertRaises(ValueError):bundle.verify(root)
            p.chmod(restore);bundle.verify(root)
        empty=root/"extra";empty.mkdir(mode=0o700)
        with self.assertRaises(ValueError):bundle.verify(root)
        empty.rmdir();bundle.verify(root)
        alias=self.root/"alias";alias.symlink_to(root,target_is_directory=True)
        with self.assertRaises(ValueError):bundle.verify(alias)
        other=self.root/"manifest-copy";other.write_bytes(manifest.read_bytes());other.chmod(0o600)
        manifest.unlink();manifest.symlink_to(other)
        with self.assertRaises(ValueError):bundle.verify(root)

    @unittest.skipUnless(HOSTS and shutil.which("cc") and os.getuid()!=0,"local normal-user ELF fixture")
    def test_full_neutral_staging_and_failed_publication_cleanup(self):
        work=self.root/"work";source=work/"source";build=work/"build";ally=self.root/"ally"
        for p in (source,build/"src",build/"layer",ally):p.mkdir(parents=True)
        for name in bundle.EXECUTABLES:
            shutil.copyfile("/usr/bin/true",build/"src"/name)
        c=write(self.root/"layer.c",b"int neutral_layer(void){return 1;}\n")
        subprocess.run(["cc","-shared","-fPIC",str(c),"-o",str(build/"layer"/bundle.LAYER)],check=True,timeout=15)
        value={"file_format_version":"1.0.0","layer":{"name":"VK_LAYER_FROG_gamescope_wsi_x86_64","type":"GLOBAL",
            "api_version":"1.3.221","implementation_version":"1","description":"Gamescope WSI (XWayland Bypass) Layer (x86_64)",
            "functions":{"vkNegotiateLoaderLayerInterfaceVersion":"vkNegotiateLoaderLayerInterfaceVersion"},
            "enable_environment":{"ENABLE_GAMESCOPE_WSI":"1"},"disable_environment":{"DISABLE_GAMESCOPE_WSI":"1"},
            "library_path":"/usr/local/lib/"+bundle.LAYER}}
        write(build/"layer"/bundle.LAYER_JSON,json.dumps(value).encode())
        for name in bundle.SHADERS:write(build/"src"/(name+".h"),name.encode()+b"\n")
        write(source/"scripts/fixture.lua",b"neutral\n")
        write(source/"looks/fixture.cube",b"neutral\n")
        write(source/"LICENSE",b"synthetic fixture\n")
        write(ally/"LICENSE",b"synthetic fixture\n")
        write(ally/"THIRD_PARTY_NOTICES.md",b"synthetic fixture\n")
        profile={"wrap_mode":"nodownload","werror":True,"auto_features":"enabled","input_emulation":"disabled",
              "enable_openvr_support":False,"enable_gamescope":True,"enable_gamescope_wsi_layer":True,
              "enable_tests":False,"benchmark":"disabled","force_fallback_for":["libliftoff","vkroots","wlroots-0.20","libdisplay-info"]}
        write(build/"meson-info/intro-buildoptions.json",json.dumps([{"name":k,"value":v} for k,v in profile.items()]).encode())
        binary=build/"src/gamescope";bid=bundle.elf_extra(binary)[1]
        evidence=[binary,*[build/"src"/(name+".h") for name in bundle.SHADERS]]
        log=write(self.root/"compile.log",(f"{binary}: neutral ELF BuildID[sha1]={bid}\n"+"\n".join(f"{bundle.digest(p)[0]}  {p}" for p in evidence)+"\n").encode())
        output=self.root/"output"
        with patch.object(bundle,"check_patched_source",return_value=(synthetic_patch_map("0-9"),{"source.c":"0"*64})):
            info=bundle.stage_bundle(work,ally,"a"*40,log,output,HOSTS,"0-9")
            self.assertEqual(info["stage_profile"],"0-9")
            self.assertFalse(info["runtime_verified"])
            self.assertFalse((output/"runtime/src/gamescope").exists())
            self.assertTrue((output/"runtime/src/gamescope-allyfg").is_file())
            self.assertTrue((output/"runtime/src/gamescopereaper").is_file())
            self.assertEqual(bundle.verify(output)["main_elf_sha256"],bundle.digest(binary)[0])
            manifest=output/"manifest.json";original=manifest.read_bytes()
            for mutation in ("wrong-stage9","missing-predecessor","extra-stage10","relabel-stage8","relabel-stage7"):
                wrong=json.loads(original)
                if mutation=="wrong-stage9":wrong["patches"][bundle.STAGE9]="0"*64
                elif mutation=="missing-predecessor":wrong["patches"].pop(bundle.PATCHES[0])
                elif mutation=="extra-stage10":wrong["patches"]["gamescope-stage10-unqualified.patch"]="b"*64
                elif mutation=="relabel-stage8":wrong["stage_profile"]="0-8"
                else:wrong["stage_profile"]="0-7"
                manifest.write_text(json.dumps(wrong))
                with self.assertRaises(ValueError):bundle.verify(output)
            manifest.write_bytes(original);bundle.verify(output)
            self.assertFalse(any("libc.so.6" in path for path in info["files"]))
            with self.assertRaises(ValueError):bundle.stage_bundle(work,ally,"a"*40,log,output,HOSTS,"0-9")
            failed=self.root/"failed"
            with patch.object(bundle,"publish",side_effect=OSError("synthetic race")):
                with self.assertRaises(OSError):bundle.stage_bundle(work,ally,"a"*40,log,failed,HOSTS,"0-9")
            self.assertFalse(failed.exists())
            self.assertEqual(list(self.root.glob(".allyfg-bundle-*")),[])
            bundle.verify(output)
    def test_inactive_wsi_manifest_relative_only(self):
        source=self.root/"original.json"
        value={"file_format_version":"1.0.0","layer":{"name":"VK_LAYER_FROG_gamescope_wsi_x86_64","type":"GLOBAL",
            "api_version":"1.3.221","implementation_version":"1","description":"Gamescope WSI (XWayland Bypass) Layer (x86_64)",
            "functions":{"vkNegotiateLoaderLayerInterfaceVersion":"vkNegotiateLoaderLayerInterfaceVersion"},
            "enable_environment":{"ENABLE_GAMESCOPE_WSI":"1"},"disable_environment":{"DISABLE_GAMESCOPE_WSI":"1"},
            "library_path":"/usr/local/lib/"+bundle.LAYER}}
        write(source,json.dumps(value).encode())
        result=json.loads(bundle.layer_manifest(source))
        self.assertEqual(result["layer"]["library_path"],"../runtime/layer/"+bundle.LAYER)
        self.assertEqual(json.loads(source.read_text()),value)
        value["layer"]["enable_environment"]={"ALWAYS":"1"}
        write(source,json.dumps(value).encode())
        with self.assertRaises(ValueError):bundle.layer_manifest(source)


if __name__=="__main__":unittest.main()
