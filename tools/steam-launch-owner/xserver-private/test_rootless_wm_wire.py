"""Actual credentialled neutral socketpair peer; no Xwayland or game."""
import array,os,socket,struct,sys,tempfile,unittest,fcntl
import headless_runtime as runtime
import rootless_wm_wire as w
from launch_owner import child_birth
PEER=r'''
import socket,struct,sys,time
s=socket.socket(fileno=int(sys.argv[1]));wrong=sys.argv[2];s.settimeout(4)
def read(n):
 b=b''
 while len(b)<n:
  x=s.recv(n-len(b));assert x;b+=x
 return b
def req(expected):
 h=read(4);raw=h+read(struct.unpack_from('<H',h,2)[0]*4-4);assert raw==expected,(raw,expected)
def reply(seq,fields=b'',body=b''):
 b=bytearray(32);struct.pack_into('<BBHI',b,0,1,0,seq,len(body)//4);b[8:8+len(fields)]=fields;s.sendall(b+body)
def named(op,name):return struct.pack('<BBHHH',op,0,(8+((len(name)+3)&~3))//4,len(name),0)+name+bytes((-len(name))%4)
assert read(12)==struct.pack('<BBHHHHH',ord('l'),0,11,0,0,0,0)
fixed=struct.pack('<IIIIHH8B4x',1,0x100000,0xfffff,0,3,4096,1,1,0,0,32,32,8,255)
pix=struct.pack('BBB5x',24,32,32);screen=struct.pack('<IIIIIHHHHHHIBBBB',1,2,0xffffff,0,0,320,240,100,75,1,1,3,0,0,24,1)
depth=struct.pack('<BBH4x',24,0,1);visual=struct.pack('<IBBHIII4x',3,4,8,256,0xff0000,0xff00,0xff)
body=fixed+b'abc\0'+pix+screen+depth+visual
s.sendall(struct.pack('<BBHHH',1,0,11,0,len(body)//4)+body)
req(named(98,b'Composite'));reply(1,bytes([1,142]))
req(struct.pack('<BBHII',142,0,3,0,4));reply(2,struct.pack('<II',0,4))
req(struct.pack('<BBHIB3x',142,2,3,1,1));req(struct.pack('<BBHIII',2,0,4,1,1<<11,(1<<20)|(1<<19)))
req(struct.pack('<BBHIIhhHHHHII',1,0,8,0x100001,1,0,0,1,1,0,2,0,0));req(named(16,b'WM_S0'));reply(6,struct.pack('<I',9))
req(struct.pack('<BBHIII',22,0,4,0x100001,9,0));req(struct.pack('<BBHI',23,0,2,9));reply(8,struct.pack('<I',0 if wrong=='owner' else 0x100001))
if wrong=='owner':time.sleep(3);sys.exit(0)
e=bytearray(32);struct.pack_into('<BBHII',e,0,20,0,8,1,0x200002 if wrong=='map' else 0x200001);s.sendall(e)
if wrong=='map':time.sleep(3);sys.exit(0)
req(struct.pack('<BBHI',8,0,2,0x200001));req(struct.pack('<BBHI',3,0,2,0x200001));b=bytearray(32);struct.pack_into('<BBHI',b,0,1,0,10,3);b[26]=2;s.sendall(b+bytes(12));time.sleep(3)
'''
class WM(unittest.TestCase):
 def test_exact_bootstrap_and_map(self):self.run_case('ok')
 def test_wrong_owner(self):self.run_case('owner')
 def test_wrong_map(self):self.run_case('map')
 def test_socket_flag_mutations_terminal(self):
  for mutation in ('nonblock','cloexec','passcred','passpidfd','passsec','timestamp'):
   with self.subTest(mutation=mutation):
    a,b=socket.socketpair();a.setblocking(False);a.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
    with a,b,tempfile.TemporaryDirectory() as work:
     with runtime.Child([sys.executable,'-I','-B','-c',PEER,str(b.fileno()),'ok'],{'PATH':'/usr/bin'},work,(b.fileno(),)) as child:
      b.close();wm=w.PrivateWM(a,child,child_birth(child.proc.pid));fd=a.fileno()
      if mutation=='nonblock':
       before=fcntl.fcntl(fd,fcntl.F_GETFL);fcntl.fcntl(fd,fcntl.F_SETFL,before&~os.O_NONBLOCK)
       restore=lambda:fcntl.fcntl(fd,fcntl.F_SETFL,before)
      elif mutation=='cloexec':
       os.set_inheritable(fd,True);restore=lambda:os.set_inheritable(fd,False)
      else:
       opt={'passcred':socket.SO_PASSCRED,'passpidfd':w.SO_PASSPIDFD,'passsec':34,'timestamp':29}[mutation]
       a.setsockopt(socket.SOL_SOCKET,opt,mutation!='passcred')
       restore=lambda:a.setsockopt(socket.SOL_SOCKET,opt,mutation=='passcred')
      try:
       with self.assertRaises(ValueError):wm.current()
      finally:restore()
      with self.assertRaises(ValueError):wm.current()
      os.fstat(fd)
 def test_unexpected_kernel_pidfd_disposed(self):
  c,d=socket.socketpair()
  with c,d:
   c.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
   c.setsockopt(socket.SOL_SOCKET,w.SO_PASSPIDFD,1)
   d.sendall(b'x')
   _,anc,flags,_=c.recvmsg(1,w.ANCILLARY,socket.MSG_CMSG_CLOEXEC)
   fds=[array.array('i',data)[0] for level,kind,data in anc if level==socket.SOL_SOCKET and kind==w.SCM_PIDFD]
   self.assertEqual(len(fds),1);os.fstat(fds[0])
   self.assertFalse(w.checked_ancillary(anc,flags,(os.getpid(),os.getuid(),os.getgid())))
   with self.assertRaises(OSError):os.fstat(fds[0])
 def test_socket_fd_replacement_terminal(self):
  a,b=socket.socketpair();a.setblocking(False);a.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
  with a,b,tempfile.TemporaryDirectory() as work:
   with runtime.Child([sys.executable,'-I','-B','-c',PEER,str(b.fileno()),'ok'],{'PATH':'/usr/bin'},work,(b.fileno(),)) as child:
    b.close();wm=w.PrivateWM(a,child,child_birth(child.proc.pid));fd=a.fileno()
    saved=os.dup(fd)
    replacement,other=socket.socketpair()
    with replacement,other:
     replacement.setblocking(False);replacement.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
     try:
      os.dup2(replacement.fileno(),fd,inheritable=False)
      with self.assertRaises(ValueError):wm.current()
      self.assertEqual(os.fstat(fd).st_ino,os.fstat(replacement.fileno()).st_ino)
      other.sendall(b'x');self.assertEqual(a.recv(1),b'x')
     finally:
      os.dup2(saved,fd,inheritable=False);os.close(saved)
     with self.assertRaises(ValueError):wm.current()
 def run_case(self,mode):
  a,b=socket.socketpair();a.setblocking(False);a.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
  with a,b,tempfile.TemporaryDirectory() as work:
   with runtime.Child([sys.executable,'-I','-B','-c',PEER,str(b.fileno()),mode],{'PATH':'/usr/bin'},work,(b.fileno(),)) as child:
    b.close();wm=w.PrivateWM(a,child,child_birth(child.proc.pid))
    if mode=='owner':
     with self.assertRaises(ValueError):wm.bootstrap()
    else:
     self.assertEqual(wm.bootstrap(),(1,0x100001))
     if mode=='map':
      with self.assertRaises(ValueError):wm.map_explicit(0x200001)
     else:self.assertTrue(wm.map_explicit(0x200001))
if __name__=='__main__':unittest.main()
