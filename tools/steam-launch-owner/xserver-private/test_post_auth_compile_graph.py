"""Mandatory actual neutral Ninja omitted-C-target regression, no Xserver."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import verify_post_auth_compile as v


class CompileGraph(unittest.TestCase):
    def test_graph_parser(self):
        with tempfile.TemporaryDirectory() as work:
            build=Path(work)
            self.assertEqual(v.graph_objects(build,'a.o: c_COMPILER\nother: phony\nb.o: c_COMPILER\n'),{build/'a.o',build/'b.o'})
            for raw in ('a.o: phony\n','a.o: c_COMPILER\na.o: c_COMPILER\n','../escape.o: c_COMPILER\n','not-object: c_COMPILER\n'):
                with self.assertRaises(ValueError):v.graph_objects(build,raw)

    def test_actual_ninja_omitted_extra_target(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);source=root/'xwayland-26.1.0';build=root/'build';build.mkdir();(build/'hw/xwayland').mkdir(parents=True)
            names=sorted(v.EXPECTED)+['ordinary_extra.c'];entries=[];objects=[]
            ninja=['rule c_COMPILER','  command = cc '+v.MACRO+' -c $in -o $out']
            for i,name in enumerate(names):
                src=source/name;src.parent.mkdir(parents=True,exist_ok=True)
                src.write_text(('int main(void){return 0;}\n'+''.join('void '+x+'(void){}\n' for x in sorted(v.REQUIRED))) if i==0 else f'int neutral_{i};\n')
                obj=build/f'obj{i}.o';argv=['cc',v.MACRO,'-c',str(src),'-o',str(obj)]
                entries.append(dict(directory=str(build),file=str(src),arguments=argv,output=str(obj)));objects.append(str(obj))
                ninja.append(f'build {obj.name}: c_COMPILER {src}')
            (build/'build.ninja').write_text('\n'.join(ninja)+'\n')
            subprocess.run(['ninja','-C',str(build)],check=True,timeout=15)
            subprocess.run(['cc',*objects,'-o',str(build/'hw/xwayland/Xwayland')],check=True,timeout=10)
            def check():
                (build/'compile_commands.json').write_text(json.dumps(entries));v.verify(root)
            check()
            extra=entries.pop()
            with self.assertRaisesRegex(ValueError,'Ninja/compiler argv target mismatch'):check()
            entries.append(extra)
            macro_index=entries[-1]['arguments'].index(v.MACRO)
            entries[-1]['arguments'].pop(macro_index)
            with self.assertRaisesRegex(ValueError,'layout macro'):check()
            entries[-1]['arguments'].insert(macro_index,v.MACRO)
            entries[0]['arguments'].append('-D'+v.FORBIDDEN_MACRO)
            with self.assertRaisesRegex(ValueError,'layout macro'):check()
            entries[0]['arguments'].pop();entries[0]['arguments'].append(v.MACRO+'=0')
            with self.assertRaisesRegex(ValueError,'layout macro'):check()
            entries[0]['arguments'].pop()
            source_index=entries[-1]['arguments'].index('-c')+1
            original=entries[-1]['arguments'][source_index];entries[-1]['arguments'][source_index]=entries[0]['file']
            with self.assertRaisesRegex(ValueError,'source operand'):check()
            entries[-1]['arguments'][source_index]=original
            entries[-1]['directory']=str(source)
            with self.assertRaisesRegex(ValueError,'working directory'):check()
            entries[-1]['directory']=str(build)
            entries.append(dict(entries[-1]))
            with self.assertRaisesRegex(ValueError,'duplicate C compiler object'):check()
            entries.pop();check()
            print('PASS actual Ninja omitted-extra C layout target refusal; exact neutral graph restored')

if __name__=='__main__':unittest.main()
