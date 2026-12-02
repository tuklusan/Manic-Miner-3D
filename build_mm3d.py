#!/usr/bin/env python3
"""Build Manic Miner 3D (RC6) from your copy of the original game.

Run either command:
  python build_mm3d.py ManicMiner.tzx.zip
  python build_mm3d.py ManicMiner.tzx

The original ZIP is available here:
https://worldofspectrum.net/pub/sinclair/games/m/ManicMiner.tzx.zip
ZIP: 14,220 bytes, SHA-256:
86fecf768916322848cab60dbdf4fbe51299c79edd071ef5ee254ff0b123585e
The ZIP contains Manic Miner.tzx (33,205 bytes), SHA-256:
3c9bbf17c2a9f4c0aa10e2799d127c05d1b24de639a14adedc935c5667dfa724

You don't need to unzip or rename the file. Other supported tapes work if
all four required memory ranges match. The file name and whole-file hash
are not used to decide whether the tape is compatible.

Output: Manic-Miner-3D-48K.tzx. No extra Python packages needed.
Private copy for now; permission to share some of the music and artwork
still needs to be confirmed.
"""
import argparse
import base64
import collections
import functools
import hashlib
import itertools
import operator
import struct
import sys
import zlib
import zipfile
from pathlib import Path

OUTPUT = 'Manic-Miner-3D-48K.tzx'
OUTPUT_SHA = '70b7bd52c5404a2f2b85b8ee177fffb73673e50b44df2cdbcef437a1f42698b8'
BASE = 0x5d00
REGIONS = (
    (0x8200, 0x8300, '13350623135d0a2e78a26f01e6d5b645b2c777510e3f613cb28ba99bf640992e'),
    (0x8408, 0x8418, '02a5efcb0e60af90f56a44b1e999ee68de7e9607b04801c9654515a68b847484'),
    (0xa000, 0xa800, '3a1a301e196bacdafa24140d3eab012954c3748390418c0a356b04224850dea5'),
    (0xb000, 0x10000, '2b39463ceb86a1a139c77a3b7c3ccdc492a415917ffc2158507f56b456c9cc38'),
)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def extract_code(tape):
    if len(tape)<10 or tape[:8]!=b'ZXTape!\x1a' or tape[8]!=1:
        raise ValueError('Not a supported TZX v1 tape')
    pos=10; candidates=[]; pending=None
    while pos<len(tape):
        kind=tape[pos]; pos+=1
        if kind==0x10:
            if pos+4>len(tape): raise ValueError('Truncated standard block header')
            n=int.from_bytes(tape[pos+2:pos+4],'little'); pos+=4
            if n<2 or pos+n>len(tape): raise ValueError('Truncated/invalid standard block')
            raw=tape[pos:pos+n]; pos+=n
            if functools.reduce(operator.xor,raw,0): raise ValueError('Invalid Spectrum block checksum')
            if n==19 and raw[0]==0:
                pending=(raw[1],*struct.unpack_from('<HH',raw,12))
            else:
                if raw[0]==255 and n==32770 and (pending is None or pending==(3,32768,32768)):
                    candidates.append(raw[1:-1])
                pending=None
        elif kind in (0x20,0x30,0x31,0x32,0x33,0x35,0x5a):
            # Check the length before skipping pauses and other tape information.
            size={0x20:2,0x30:1,0x31:2,0x32:2,0x33:1,0x35:20,0x5a:9}[kind]
            if pos+size>len(tape): raise ValueError('Truncated TZX metadata')
            h=tape[pos:pos+size]; pos+=size
            extra={0x20:0,0x30:h[0],0x31:h[-1],0x32:int.from_bytes(h,'little'),0x33:3*h[0],0x35:int.from_bytes(h[-4:],'little'),0x5a:0}[kind]
            if pos+extra>len(tape): raise ValueError('Truncated TZX metadata payload')
            pos+=extra
        else: raise ValueError(f'Unsupported TZX block 0x{kind:02x}; use the reference WoS release')
    matching=[c for c in candidates if all(digest(c[a-0x8000:b-0x8000])==h for a,b,h in REGIONS)]
    if not candidates:
        raise ValueError('No original 32K code block found at 0x8000')
    if not matching:
        mismatches = [[f'{a:04X}-{b-1:04X}' for a,b,h in REGIONS
                       if digest(c[a-0x8000:b-0x8000]) != h] for c in candidates]
        raise ValueError('Required source-data SHA-256 mismatch in region(s): ' +
                         '; '.join(', '.join(m) for m in mismatches))
    # We only use the checked bytes, so any matching block will do.
    return matching[0]

def unpack_literal(encoded):
    return zlib.decompress(base64.b85decode(encoded))

def pack_bank(data,base):
 n=len(data);seen=collections.defaultdict(list);opt=[None]*n;dp=[0]*(n+1);prev=[]
 for i in range(n):
  prev.append(seen[data[i:i+3]][:]);seen[data[i:i+3]].append(i)
 for i in range(n-1,-1,-1):
  best=(10**9,b'',1)
  def consider(code,l):
   nonlocal best
   c=len(code)+dp[i+l]
   if c<best[0]:best=(c,code,l)
  for l in range(1,min(31,n-i)+1):consider(bytes([l])+data[i:i+l],l)
  if data[i]==0:
   for l in range(1,min(32,n-i)+1):
    if data[i+l-1]:break
    consider(bytes([31+l]),l)
  for p in reversed(prev[i]):
   m=0
   while m<min(66,n-i) and data[p+m]==data[i+m]:m+=1
   d=i-p
   if d<=16:
    for l in range(3,min(6,m)+1):consider(bytes([64+16*(l-3)+d-1]),l)
   if d<=256:
    for l in range(3,m+1):consider(bytes([128+l-3,d-1]),l)
   else:
    for l in range(3,m+1):consider(bytes([192+l-3,(base+p)&255,(base+p)>>8]),l)
  dp[i]=best[0];opt[i]=best[1:]
 out=bytearray();i=0
 while i<n:code,l=opt[i];out.extend(code);i+=l
 return bytes(out)+b'\0'

def pack_tiles(tiles):
    """Compress the tiles using one shared table of byte pairs."""
    keys=sorted(tiles)
    rows=[[a[i:i+2] for i in range(2,len(a),2)] for a in (tiles[k] for k in keys)]
    counts=collections.Counter(pair for row in rows for pair in row)
    leaves=[pair for pair,_ in sorted(counts.items(),key=lambda t:(-t[1],t[0]))[:128]]
    ids={pair:i for i,pair in enumerate(leaves)}
    seq=[[ids.get(pair,256+int.from_bytes(pair,'big')) for pair in row] for row in rows]
    dictionary=list(leaves)
    while len(dictionary)<254:
        counts=collections.Counter((a,b) for row in seq for a,b in zip(row,row[1:]) if a<254 and b<254)
        if not counts: break
        pair,n=min(counts.items(),key=lambda t:(-t[1],t[0]))
        if n<2: break
        idx=len(dictionary);dictionary.append(bytes(pair))
        for j,row in enumerate(seq):
            result=[];i=0
            while i<len(row):
                if i+1<len(row) and (row[i],row[i+1])==pair: result.append(idx);i+=2
                else: result.append(row[i]);i+=1
            seq[j]=result
    packed={}
    for k,row in zip(keys,seq):
        stream=bytearray(tiles[k][:2])
        for token in row:
            if token<254:stream.append(token)
            else:stream.extend(b'\xff'+(token-256).to_bytes(2,'big'))
        stream.append(254);packed[k]=bytes(stream)
        if len(tiles[k])>0x600:raise ValueError('Tile scratch overflow')
    return len(leaves),b''.join(dictionary),packed

def zx_offset(xbyte, y):
    if not 0 <= xbyte < 32 or not 0 <= y < 192:
        raise ValueError(f'Offscreen coordinate {xbyte},{y}')
    return ((y&192)<<5)|((y&7)<<8)|((y&56)<<2)|xbyte

def source_willy(raw):
    rows=[int.from_bytes(raw[i:i+2],'big') for i in range(0,32,2)]
    neck=[x for x in range(16) if rows[6]&(0x8000>>x)]
    dx=7-neck[0]
    rows=[(r>>dx if dx>=0 else r<<(-dx))&65535 for r in rows]
    mask=[]
    for y in range(16):
        r=0
        for q in rows[max(0,y-1):min(16,y+2)]: r|=q
        mask.append((r|(r>>1)|(r<<1))&65535)
    return bytes(v for y in range(16) for j in (8,0) for v in (255^((mask[y]>>j)&255),(rows[y]>>j)&255))

def mini_willy(raw):
    rows=[int.from_bytes(raw[i:i+2],'big') for i in range(0,32,2)]
    neck=[x for x in range(16) if rows[6]&(0x8000>>x)]
    dx=7-neck[0]
    rows=[(r>>dx if dx>=0 else r<<(-dx))&65535 for r in rows]
    bounds=[(16*y*2+7)//14 for y in range(8)]
    result=[]
    for lo,hi in zip(bounds,bounds[1:]):
        v=0
        for x in range(8):
            count=sum(bool(rows[y]&(0x8000>>j)) for y in range(lo,hi) for j in (2*x,2*x+1))
            if (count*255+(hi-lo))//(2*(hi-lo))>=64:v|=128>>x
        result.append(v)
    return bytes(result)

def guardian_data(rooms):
    reverse=bytes(int(f'{b:08b}'[::-1],2) for b in range(256))
    ids={}; data=bytearray(); banks=[]
    for n,room in enumerate(rooms):
        frames=[]
        for j in range(8):
            offset=768+32*(j|4 if n in (7,11) else j)
            raw=room[offset:offset+32]
            mirror=bytes(reverse[raw[i^1]] for i in range(32))
            canonical=min(raw,mirror)
            if canonical not in ids:
                ids[canonical]=len(data)//32; data.extend(canonical)
            frames.append(ids[canonical] | (128 if raw!=canonical else 0))
        bank=bytes(frames)
        if bank not in banks:banks.append(bank)
    return pack_bank(bytes(data),0xd800),banks

def title_stream(raw):
    alphabet='ABCDEFGHIJKLMNOPQRSTUVWXYZ '
    codes=[alphabet.index(ch) if ch in alphabet else 27 for ch in raw.decode('ascii').strip().upper()]+[31]
    bits=''.join(f'{v:05b}' for v in codes);bits+='0'*(-len(bits)%8)
    return bytes(int(bits[i:i+8],2) for i in range(0,len(bits),8))

def grid_stream(raw):
    attrs=raw[544:616:9]; out=bytearray()
    for k,g in itertools.groupby(raw[:512]):
        n=len(list(g));kind=attrs.index(k) if k in attrs else 255
        while n:
            c=min(n,255 if kind==255 else 31 if kind==7 else 32)
            out.extend((255,c,kind) if kind==255 else ((c-1)*8+kind,));n-=c
    return bytes(out)+b'\xff\x00'

def pack_rooms(raw):
    counts=collections.Counter(v for data in raw for v in data)
    leaves=[v for v,_ in sorted(counts.items(),key=lambda t:(-t[1],t[0]))[:160]]
    ids={v:i for i,v in enumerate(leaves)};seq=[[ids.get(v,256+v) for v in data] for data in raw];pairs=[]
    for i in range(len(leaves),254):
        counts=collections.Counter((a,b) for data in seq for a,b in zip(data,data[1:]) if a<254 and b<254)
        if not counts:break
        pair,n=min(counts.items(),key=lambda t:(-t[1],t[0]))
        if n<3:break
        pairs.append(pair)
        for j,data in enumerate(seq):
            result=[];k=0
            while k<len(data):
                if k+1<len(data) and (data[k],data[k+1])==pair:result.append(i);k+=2
                else:result.append(data[k]);k+=1
            seq[j]=result
    streams=[]
    for data in seq:
        stream=bytearray()
        for token in data:
            if token<254:stream.append(token)
            else:stream.extend((255,token-256))
        stream.append(254);streams.append(bytes(stream))
    return bytes(leaves)+bytes(v for pair in pairs for v in pair)+b''.join(streams)

def regenerate(code):
    ram=lambda a,b:code[a-0x8000:b-0x8000]
    rooms=[ram(a,a+1024) for a in range(0xb000,0x10000,1024)]
    guardians,banks=guardian_data(rooms)
    willy=ram(0x8200,0x8300)
    landscape=ram(0xa000,0xa800)
    result={
        'collision_willy':willy,
        'player_direction_table':ram(0x8408,0x8418),
        'game_over_pedestal':ram(0xb6e0,0xb700),
        'game_over_boot':ram(0xbae0,0xbb00),
        'eugene_bank':rooms[4][736:768],
        'willy_bank':pack_bank(b''.join(source_willy(willy[i:i+32]) for i in range(0,256,32)),0xdc00),
        'hud_mini':mini_willy(willy[:32]),
        'final_landscape':pack_bank(bytes(landscape[zx_offset(x,y+i)] for y in range(0,64,8) for x in range(32) for i in range(8)),0xec00),
        'guardian_source_bank':guardians,
        'room_data':pack_rooms([unpack_literal(before)+grid_stream(room)+unpack_literal(after) for room,(before,after) in zip(rooms,ROOM_FRAGMENTS)]),
    }
    result.update({f'guardian_bank_{i}':b for i,b in enumerate(banks)})
    result.update({f'kong_art_{i}':rooms[7][768+32*i:800+32*i] for i in range(4)})
    result.update({f'hud_title_{i}':title_stream(r[512:544]) for i,r in enumerate(rooms,1)})
    tiles={name:unpack_literal(data) for name,data in AUTHORED_TILES.items()}
    for name,addr in [('celebration_willy',0x8260),('celebration_guardian',0xb2e0)]:
        tiles[name]=bytes([2,16])+bytes(v for b in ram(addr,addr+32) for v in (255,b))
    _,dictionary,packed=pack_tiles(tiles)
    result.update(packed);result['tile_dictionary']=dictionary
    return result

def assemble(image,overlay):
    def block(flag,data):
        raw=bytes([flag])+data
        return raw+bytes([functools.reduce(operator.xor,raw,0)])
    def header(kind,name,l,p1,p2):return block(0,struct.pack('<B10sHHH',kind,name.encode().ljust(10,b' '),l,p1,p2))
    def num(n):return str(n).encode()+b'\x0e\x00\x00'+struct.pack('<H',n)+b'\x00'
    line=b'\xfd'+num(49151)+b':\xef""\xaf:\xf9\xc0'+num(49152)+b'\r'
    basic=struct.pack('>H',10)+struct.pack('<H',len(line))+line
    def load(addr,n):return bytes.fromhex('dd 21')+struct.pack('<H',addr)+b'\x11'+struct.pack('<H',n)+bytes.fromhex('3e ff 37 cd 56 05 30 fe f3')
    boot=bytes.fromhex('f3 31 fe bf')+load(BASE,len(image))+load(0xc100,len(overlay))+bytes.fromhex('cd 00 c1 c3')+struct.pack('<H',BASE)
    blocks=[header(0,'MM3D',len(basic),10,len(basic)),block(255,basic),header(3,'BOOT',len(boot),49152,32768),block(255,boot),block(255,image),block(255,overlay)]
    return b'ZXTape!\x1a\x01\x14'+b''.join(b'\x10'+struct.pack('<HH',1000,len(b))+b for b in blocks)

def build(tape):
    derived=regenerate(extract_code(tape))
    image=bytearray(25263);covered=bytearray(len(image))
    def install(addr,data):
        off=addr-BASE; end=off+len(data)
        if off<0 or end>len(image) or any(covered[off:end]):raise ValueError(f'Overlapping/out-of-range image section {addr:04x}')
        image[off:end]=data;covered[off:end]=b'\x01'*len(data)
    for name,addr,size in DERIVED_LAYOUT:
        data=derived[name]
        if len(data)!=size:raise ValueError(f'Regenerated {name} length differs: {len(data)} != {size}')
        install(addr,data)
    for addr,encoded in FIXED_SECTIONS:install(addr,unpack_literal(encoded))
    if not all(covered):raise ValueError('Incomplete RC6 image')
    overlay=b''.join(unpack_literal(part) for part in STARTUP_SECTIONS)
    output=assemble(image,overlay)
    if len(output)!=35363 or digest(output)!=OUTPUT_SHA:raise ValueError('RC6 output verification failed; no output written')
    return output

MAX_TAPE_SIZE = 16 * 1024 * 1024
MAX_ZIP_MEMBERS = 256


def read_input(path):
    # Look at the contents rather than the file extension.
    with path.open('rb') as f:
        magic = f.read(8)
        if magic == b'ZXTape!\x1a':
            f.seek(0)
            tape = f.read(MAX_TAPE_SIZE + 1)
            if len(tape) > MAX_TAPE_SIZE:
                raise ValueError('TZX is too large (limit: 16 MiB)')
            return tape

    if not zipfile.is_zipfile(path):
        if magic.startswith(b'PK'):
            raise ValueError('Invalid or truncated ZIP file')
        raise ValueError('Expected an original TZX or a ZIP containing one')

    # Read the tape directly from the ZIP; never unpack files onto disk.
    matches = []
    errors = []
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) > MAX_ZIP_MEMBERS:
                raise ValueError('ZIP contains too many entries (limit: 256)')
            total = 0
            for member in members:
                if member.is_dir():
                    continue
                with archive.open(member) as f:
                    head = f.read(8)
                    if head != b'ZXTape!\x1a':
                        continue
                    if member.file_size > MAX_TAPE_SIZE:
                        raise ValueError('TZX in ZIP is too large (limit: 16 MiB)')
                    total += member.file_size
                    if total > 4 * MAX_TAPE_SIZE:
                        raise ValueError('ZIP contains too much tape data (limit: 64 MiB)')
                    tape = head + f.read(MAX_TAPE_SIZE + 1 - len(head))
                    if len(tape) != member.file_size or len(tape) > MAX_TAPE_SIZE:
                        raise ValueError('Incorrect TZX size in ZIP')
                try:
                    extract_code(tape)
                except ValueError as exc:
                    errors.append(f'{member.filename}: {exc}')
                else:
                    matches.append(tape)
            if not matches:
                detail = '; '.join(errors) or 'No TZX found in ZIP'
                raise ValueError(f'No compatible Manic Miner tape in ZIP: {detail}')
            # Every match has the same required bytes; the first is enough.
            return matches[0]
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error) as exc:
        raise ValueError(f'Cannot read ZIP: {exc}') from exc


def main():
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter,add_help=False)
    parser.add_argument('-h','--help','--h','-?','--?',action='help',help='Show this help and exit')
    parser.add_argument('input',type=Path,metavar='TZX_OR_ZIP',help='Your original Manic Miner tape, either as a TZX or inside a ZIP')
    if len(sys.argv) == 1:
        parser.print_help()
        return
    args=parser.parse_args()
    try:
        if args.input.resolve() == Path(OUTPUT).resolve():
            raise ValueError('Input and output must be different files')
        output=build(read_input(args.input))
        Path(OUTPUT).write_bytes(output)
    except (OSError,ValueError) as e:parser.exit(1,f'Error: {e}\n')
    print(f'{OUTPUT}: {len(output)} bytes; SHA-256 {digest(output)}')

# Room layout data for the 3D version. The original collision grids come from the tape.
ROOM_FRAGMENTS = [('c-jH108{@5#sC(~fUL%W@4x|a&VrQAg6F`43e1B|$b?SH1+MsT$^>xCg|qmQ%!Ad)h6l`tugZwg%7RD8iEGXZuF4A0&I%OL3pLh;?Z^T#&<HZtjF<U!&<DxLgY3+MFVKg_%!3NhgDup9aL|L3)Pt+UjaAHz56BIZ$_@6)4VBc6005{>VAwZ#5C{zb&;UzKVB}YM5FiHuAU~{I>s$I;?^};sy#b;DR(l9ULspO',
  'c-qroWDsHHWRPVrV3@&hkAW|UGf-ODKfkE7qPp%s071+L8~'),
 ('c-jH108{@5#sC(~fbhnTGs=&4$^lW#kahTT$^_@YkqXKOE69;f$^-Sx5|Pe{^U9Od$Q0W62h4;B&J5!C6x0<O`HRSjt;mP)%7s(;h{%@i%n8fR1*rMQ%!3NhgDup9aL|L3)Pt(VjZ?@C^vDfJ&W$k8jg{1n005{>VAwZ#5C{zb&;U?M(CJrs5K9C91WT4waOqch5O)p#Fn6q5|62}R16+e!y#b;DWP1oBsa8P',
  'c-l*5WMpAgXRu)S#h}bMnUTYdKbBv|#L~q-IW03Mzvw>zUcd+Q'),
 ('c-jH508jr1#sC(~fULv;@Wcc(&Vdlh0q4Mp3CNeF_$<tqtN3rom$CSg%!Rl3w9JLO_y^2`^vH=P&X{V-3KQ0YXUu`l&Jn4~gHh0lbI^mw%!3NhgDup9aL|L3)Pst~4er2=GRTeg$_=r|jdjqD005{>VAwZ#5C{zb&;U_TaOqch5Kj&N1Wzwc(CJrs5JLn11Vd0sVB}YM5J&?7NO!PX>Rb6+?pu3XeF35Ya(f86a#wx',
  'c-m8AWME@uW8h~HXSm03m4VYiz+O~JUPUuHE-@uN>puWP!v>Q'),
 ('c-jG_09yYC#sG@OfzHGa5y%fT%n$a+nNY}sl+KCgz=R6Sgm1`%P0R+7&W8ugkm2}B&W7~N2hhp~N6wm7&;-rO2NKo?s>}v5)`4}<2QbnG$IOEY(1R`1gK*G;lhlJ}#EtF14O7aEZ_W+&$_;hQjsO6bQvlmHc@T6B0MG%bO913oc@P8*0R$_{PXOdsc@P{80T@4}Tk2c+TkczYTRi~10f2i5w<SyD',
  'c-nJhWMpP#WYA%-WVpa^kAdBVMNmB^J}EUL`#%6V5(YZ'),
 ('c-jHK06_l-#sC(~fDy<6lgI++z=I0RgH6bUaLNU;_>#&4)y{^o%!07Y3iHSoNzMa|$_Z!8lwtXZ$b+lQk?_s~GtvZB)&$GW8>h&I4%Qqm)SSuAf>6>ObJQNk%!3NhgbUQ4PSBu}(gU{E1a`~~Ov(-Q&W*~*jmyl9F3^qu0H{X**f)6)1Oost01Zyi=~sCWGXwtwGbv4A<X3qR5C;JeGw(qF@Dh6vJOBX!SHD{dTp3&rT#8$-0bu}@dkAEnRLK',
  'c-j+UWZ+`8V>rd|m!X}plaW1&S6Ea(E4QGytnxnqQh*1i'),
 ('c-jH408sx2#sC(~fN{!!3(f~l%!ZN3kqF9$Z_Xjr%m>oWkw?geipqnn&WG>F9M8^!64Hn7%z=o`f_2absLYm9(gw%Og9^}tE!2Z>(1VlIgKo@?kI0P{&<$tEjm^%DRnCq80542H-8Xp<KLY?T0ZLC`<X3qR7zhCvH;zvr<yUzSIS2tbSL;d;=2v+TA`Jl`Q*%<#=2v+TV+{ddcduLYTLWD9TW(t&0B-=JdkCF$O@0',
  'c-mXc$iTvSp5Y?HKL$s}Tt)^U_zwUza0L4'),
 ('c-jH>015vG#sJR54-v=@G|Uh7$eAw4hHuQGkjNu)_)yHGbNF$}rFHmo%#3;Xlgfpe_|?v)o%jmOr%uWTv&yKs__fXf=f;Py$f?u#^~x#S_|eEJ^!U=qh4=U;%7oI+f%D8O82PTs2NKY%H~B}-gNn+LHPitR(yep(Gt@44`R>dwGS-21)G(g;>&S-=)*Q#og9^}x4Au!w(2sG{kF?OQw#W^U&JFa+jquEkcF+wj(2f8As7+wlH+c{U4FJ#p??(XSS9uUT0RcRBj7ZSwS9uUC2>%ExFjD~JS9uUb4FN=V_FGF_T3k<D!CS8Zq5-jc2#$z>p#',
  'c-mXez`)8{$8d$=H$yOE9iu=9XQ-%@yo#otrHiLua9mnRWy``P%U7-4@E-u>3k~Z'),
 ('c-jHP06YH&#sC(~fM~=4io`Lj!~svvnefCh5y~MB%7%5$hUdVCE69Uz$_A0niT20@2+jxe$b@Ui2hhq9N6v(;%m*~miL1<psmKO0)Di5=nhw+<FwzEc(t^j#g9^}tE!2Z>(1VlIgAK@yZpsZP&JC5)jV{oR005{>VAwZ#5C{zb&;aaAaOqch5GM`)1Sic)0OwbE5G)G;tUs_xVCPqP5J(3BNLTMcfbkrA5Ig_?0A$2lGF(4gHe7>SuK}U~-Fyf!6;{O',
  'c-mXd$jHp%%W#f?iE%F@0}%WN03WLZkN'),
 ('c-mt>#vpd4A>-Jl=Lb5u&a~^EV=g$wHt7`mmNRW%&$MZrYx6qS-g|;;!x`>Rr`ScVw7H*a>p0i8>RkKV6U+iv*o>~Qhg@r$dZF$3nP#pF&AL~b3obNIzS7Kpf;atG9|OY*Z-yJ@l>#ih3>O%9eG{ICR|*&~Ga7iG_Xo2bxEMEhuX1L1B3vyX!okRza>iBRDUhwf!Ni(k==lJ|4giUVcso1;vQt3fN1{1n1Y&q&vZEOp7BarC;Q#=2NKQE',
  'c-rG(WaMBpU;u&t00U3~M*'),
 ('c-jH-01f}g#2Ku{fz85)FU~XY!~qe=0TIfBG|q|E%9%09frrL}bjpdyz=2Q7i3`pIE6A6r_)g5QulSP8gVo4}=f;VT%!AU%gwx6p`1mKvkw?gZi^zkn%!D=2hDXkcY0i{I`OnUS64HcL&;c^gfiuz&c=^l71MbWTr^ttO)(6MR1M1ELEz$!})&rB$1Gd%%QOJ$%#0^c(4Y1A)cFYY8(hdLs$VC9yH+c{Q1OPw)OiuvhS9uU52LU8ItxsU&S9uUH3IU)y>q%hbS9uU14FM2qa7|$3S9uUf1p!1?@>@_`UtCmNv0JPGfdKh@2pffR!v',
  'c-j+YU|?hoWzb_d!yv?H$H3{q7p!aK7MnM5%Jf-t7yJhRPqqkd'),
 ('c-jH>015vG#sC(~fM>#w@Wz1<%z~%Hi3!MqPRxdH$b*v1gp<w&v&;e2&W6*<0Vm3aNy>}!$N?47hK$UKuFR41&H}B>0r1L!HPi%(&Jbq#tIUMW$^j72g6+rxb<hW=$c9qXhsVr=3ebZs)Pr!)gOk*QGs+Ei%nirHjgZWZmedW0#Et*}iAMm~H+c{Y0RRvHFG~RDS9uUT0|7i^j!9tWS9uUP2LZTCFHmslS9uUW4gVBR?LlDV6MGOa2m%5)=|RBc6MGO0AORp`vPppD6MGO;Faa=R)Jve|6MGP7F#QB%_FG0=Ra{D3ky{}EBLD||2%<M^R{',
  'c-muSWME>IV6bCoWVp<*kC7{lMbM+Lq`a!O;XeRARR<O'),
 ('c-jHh04e_m#sC(~fM~=4io`Lj!~yTZvhc()5z4X-%9Ky|=fH<6$c(A@Zpt*T%(ZaJ7qa-1&Ib0#1S-x3D9(iQ%7cu`35v)B@W=-<)P{%3gEH2Fb<hIr%!dxv95B)fQ`RTP%!3NhgDupAPSBuG)&rB$1Gd%#F3OFM%nb<24VBW3w9E}I(2f8As7+wlH+c{U4FJ#p>`ZX!S9uU84gUlu%}W61S9uUD3jwS@)JXv6S9uU*1_5Mq??Hg^9D5Kv0001F)>}bbP+Ub^m0Pa?q5<7}2oTm``~',
  'c-q^<$jHr_&+via5W`-^T@2h#T>26U+NBlMb&W0m0d)xpF#'),
 ('c-mt>#vpd4A^lK)*RlSyhx$Jp>o-2t|KixTR|lGT&ol>|Xr6MSQ|nZl&#BJ*a}zh8;rw=jCF{(@b*I=bo)Z+g(z)tf``Z)j{Fge7u634PYCC?W?Zt^M?kin>7rF|sOq+aV+SV&=Q%>;uoZ`K3u2<v=@0%07%g^*NFiZ<(xM5x?P{PY_fnl{f!}IV;0U1U{nR0*c1Q6SSg>g>#M!yR$f$U)R{~FmJAmSceK=D=13{Qls1w=TQI8rV|>%>^c7{oM3FJ#=yIHQgO0NuM{Lj',
  'c-ni+$SB2H#c+zjn9+){n~?zs{sRCmh6F<'),
 ('c-jHP06YH&#sC(~fKJSWPtF7g%7h8b1Wd|=P0R$4%7l^31k}oe)yxD+$b?JE1k%Wa)5-*C$b@Rj1g*$~uF3@Q$b|CB1U1lvHqr!V%!Fvp1gp%1tj+}P$ci)6gf!L!%FKkz&IHHIj|$L_E!2;2(2tYUk5bHyNXU)!%8ifA4er8@005R#0N6Kq5OfUy&;V#f0OS;V5Ci}O07%V20OS;V5G()z03Z@h0OS;V5L5yK0yxB56I>u%7hI294*<OZrhW(nT2@v',
  'c-qTnWME?nXJBUh&G3N%1pWg69eV@7'),
 ('c-jHd04@Iq#sC(~fQrN*tH2-4!jJIAk2A`T)ylW)!Y2*Pr!dY6bIK75$N{y;0q4Mx3(f+y&H=N`2Gz^~O31M1_-)Dt^~wP#&W5ne1{Kf&6VQeg)&WP(hONv7HPiy|&IYN<hcecN?al_r%!3NhgDup9aL|L3)Pr-#jZMxCl+q2yz>WX_s7+wlH+c{U4FJ#pFjD~MS9uUb4FN<?EK3076MGOOC;}vAuSvk<6MGOmKmjCX5>Y_r6MGO;Q2iii(pxB8Gh8fOky~K^q5;T$2pY#+wE',
  'c-qTgU=U!AWH`fci;*jUnb)$ss<z=j05O>c3;'),
 ('c-mt>#vpd4;rW3Uu2U>Nr)KA!ke+mkJ@4Ec%~LG>XB01=X<mP7llzG&ia$NhbakKTT6d=F<B6^{=M>JKVl%nM(tfIW)wy=VYb+&~Sc)#~IDV#?>q4{cmF9vA&6BS*Pdmk%d#*SANbma-y}qaT7#LRgCfqQu6yV@xxWMqno8d`#rGN@ABa3&2Cz#E`#mFMR!7~BG_F!l9h~MH1W@oT6J}KW7%^V{T!yZ!^y@p{C<F7gn0Ed-Q?*',
  'c-m8DWRPHqV|dHJ$PmcL9>Bt{5)+@4n(-e1E<6QR'),
 ('c-jFo0nGjf#sF2yi1x^t>cj#I%7QJ*f=|c-a?Apg$O7lUhUmnwqxcERIi&ba$~vt0PR_fp_;1QOu=ugam9_Y?&b+tyv&y}>_|?dU2g<C$_$bUi!uSZvf%C{d*!UIFrrr1`$gt!1^Ul2a_|(n;Y0AF^`D@Os3Hhza6%6@~%qJAkEE@UF$UrXnXUeQW`SHvYRQVFn0jtb`5YoYO`OC_%iTPC2Fq-+4)WXNik?PI~4Auir(gSkV5wpk*j>?Tk%8l^Mja1MLb<B<c0LVZ<-8Xp<2Lk{w0m@4N=T~_U6b%8CBMnht=T~_UFbx4PXGuu_<P&=k3_t=vW^7L&<r8}lC_w!KV3AFL<r8}lOfUfeKvhXV<`a7mYyboVU^85%T(w-PT-sYb0AT=7e+UM=nOp',
  'c-rG*WMpOC!SJ3zkujLDijmz$C|6EdL)XaM#?jL+EIJ`Ix2U|nrL%A5yv4ir9yomL<bMD$i4o8'),
 ('c-lLDL^AY*(X~@EUmR)UI@7Luj=A6z+oV(MTh4T{pK0qo!Mx!N+odz?U(U68oN3EC({6gLt>awVs&nmcPcREyVKchI9&)X1`H8mUr<h-zW7fUI9B_?!@+IbN*Vy<^@P?l2V_=vT;&9izQlOld;Q}MCZ^HBNN&y3A#tq)*{lRPpF2)V+`A{|+qk+4A(1n*kwlnX41MgMN3{Qls1w=TQSu@VKDm(?UH8_}9GYmZ+fY<>XEUXzJ-VV=z>=X`0){Ohn$}w6o>M?oIvJ86}qv|;Tg40;|',
  'c-m8EWMpPEU;u&t00d_NT>'),
 ('c-j*?(~y3E<M|=U7f0H(Pc%<H$9(M+%Z3x}>ZjUzPqlwO!7O%#<-@7A^fR5tmzcw@v8*~b?cEu{<0lTkIMK{~rP=R7bK#Y?Nf$OvzQnxk8cW$3-sgvU%dYXZAL(OYIOm;k!@N?!f{S4RL$Pnd^YBW61ZKvV@~i$}b^#k>M7dc=!Al^!ob&&ka{WNCxC1YvNx7FV!xQ0Z0TBmgrnFq|10c4J#Xp0z^ZpN>0@)4$j4T0Xqgi7FVmM<mq7@nZ7&GcQ08ooqss',
  'c-m`cWME;oV_3*AkC6cg{sRCOkpm3'),
 ('c-jGn0C@jL&Jq>UhE~*)N6w0h%8ISditx&oG|(_w`K!!=&B_Ar%z_crf>qK4hsuV@$cD$vg9^}tE!2Z>(1VlIgObjT_R0;+$PMnu4G_|ekjRbz0CiUY+c$X-Yz+X=0n1MS=T~_U91Q^+TeDAK<P&=kU@!qFXNOyfT$o&qTwYtV0J{N{e+c=eKrR',
  'c-nJhWE5lF&Tx+*i!qO}m{FvInOD@#(Z$`%_dftns|KS')]

# 3D tiles and belt graphics. Some artwork still needs a copyright check.
AUTHORED_TILES = {'belt_stamp_106_0_0': 'c-mtXXFvcJ5Rm}Hj13MzlFfjDfk#>b$l~n<6331mU|>j22FeR=+yLa?xB(<`a)2t$%z!MgLe>V55eFCu000ix3*i',
 'belt_stamp_106_0_2': 'c-mtXXFvcJ5RnYTj2jz(<c$jq3_LkG3=C{$W<W7%X`mQyFHnZ<*bxQ>=HvvhLI(zh2sWS$j|AMD0}KQJ029p%4*',
 'belt_stamp_106_4_0': 'c-mtVXFvfCAc76dlwbi<$spq3#s&~|;{uT2$;kn!F*5^_jMCB|ao%2#G~2NwK$1B*0VDy@5CJxVhk+;n0B({C5C',
 'belt_stamp_106_4_2': 'c-mtVXFvfCAcD;RL`qA5NZwu$dF<E$Aeo$;03-!BZU710xB((_azHxF%pe+AfFx@JND;%q285wJ3`79{>3Iv{',
 'belt_stamp_107_0_0': 'c-mv;XMg|}28IL%#s&ulHU=IEu*d-hEC2vLivl7',
 'belt_stamp_107_0_2': 'c-mv;XMg|}28IL%#s&ulHU=IEu*d-hEC2vLivl7',
 'belt_stamp_107_4_0': 'c-mv(XMh6-1_m}DCBXtD5*Qc`Hb8`V7;pjrQThTS',
 'belt_stamp_119_0_0': 'c-mtTW`F?!APxXx2L}c=HUkC;X$b}f-d+ZVW5*6KBquX42yOsMUH~azzy$y*s0RE',
 'belt_stamp_119_4_0': 'c-mtXW<UT&5Wxx}SXh8WLNZXOabp9JdE){D15Zv40|T3x0Z>pHq=px)kbw{Y09)?`!T',
 'belt_stamp_119_4_2': 'c-mtXW<UZCK+I+UB%~#P1aB{pICks+14D8$kR`Z507za40I35j1nH1qAOrxVat8e',
 'belt_stamp_120_4_2': 'c-mtXWIzHAK+I+UB%~#P1aAY7ICk&=14A+!kR>1jQUa1?JitH*000dT1rh',
 'belt_stamp_121_0_0': 'c-mtXWxxs?fSAnyNJvWn3Eo~HaqQRu28QJ11O^7djT?ac8yA2?4oIOHNQVRiApigd&j{o',
 'belt_stamp_121_0_2': 'c-mtXWk3KH5RnYTj2jz(<c$jq3_LkG3=C{$W<W7%X`mQyFOXn60wkCdKnfcehz9`w2nR6',
 'belt_stamp_121_4_0': 'c-mtVWxxqoz+^IrVBFXMqHbIO5<EFMK$6YO3?wcs4HD<=1(9q=KqPYlSVIE?Q2+n~LkBV',
 'tile_100': 'c-mv;{m<~3=Rd=Lh6CmxlHqlI!yjgb@cM=id<=W)8xEK<6x25`yk<BEB)>DV0aff_mjIF-@(Dn4WqrechQ>UQ&gT*!5&%f?A$I',
 'tile_102': 'c-mv;|IhH5=Rd=Lh6CmxlHry8fj`U)q5K6O_!w5P?>Jz}5XxS`@QPtI`w51x4B_k?47(WiuuCwsGZe@tFsx=cSl`f)z}WVm;eizUjQ<Qj*yJDlXZXih-|(LS07>T~8~',
 'tile_103': 'c-mtT{Lk>2=RX4o9x#W{46p1D{Ac*X%n-_7@SouWAHyo<H9%QYhERrZkSxP0hSl{A3|~QfAiWF7-vgxEf&2m>y&4D));BaHFqAX0{bzU}#juB6;y=R=HU<v)g#Qfx7#UX9H-PME%!AnXTmnP_0LWuDRs',
 'tile_104': 'c-lS9u?c`c5Cp&#MGXWo6BA3Z6)W-I$Xdh}1ho@0(+3lS=hr&~S-1(7<&uiH3qrGZpJ2BWJ_buixDt%LwpwbdG4^*8y*P<ZT*SjzYrrTFXM;7Xi6=$g_C$y<8>{1S`2JnB-WPz5KY#',
 'tile_105': 'c-mtT{?G84=RX4o9x#W{46p1D{Ac*X%n-_7@SouWAHyo<H9%QYhERrZkSxP0hE?_l7`_7eKotzTKz#Nc4DBF3dj-R4Ab&OciG~D*QigDLjt5de6?@nvey}mHGZe@t{9^>FI9T8CpP?avu?=M311a_yAo>TJ`~wjEj}asb0D?z3`2',
 'tile_106': 'c-l3NF%E)25Jmrn$XJ+csiD~`*xA8VID+;jY(-^4%N@J`m12d**u)E9EZl;y&ag4Bm{+{~%xW9(*#t!T;%}IXUhb5@=)Kse(Il6pI$*%CR4+kFyahe7b@1@X#8%_XRBTt=kRva8TcU!IO_$-01`V}71<4}$S#imW^bFwggfFcFxa=^|E`ZAvM^gqY<)gClg)LPbzjhh5(R^xLv{^~@1JLAMlK',
 'tile_107': 'c-mv;|IhH5=Rd=Lh6DB>lHs5Ifj`U)^85xL_!;`yXB;qRIL`iq;W5Kw_7e;r8NRb~FzjIX!!E(l#!w)iz_6O(V0}YF0%O~Mh6hsYGyXIDV3U9FpWz>4eZzkS0Eo3Dh5',
 'tile_109': 'c-mv){>Ny4;183$!VeaH0T>4I7yM(CKk$!1z5$3IK<Nemc;pcY',
 'tile_110': 'c-mtY{LcV_{}>tm+aCau4E7E{vK~x2QcMEPgqRNi6FDNe',
 'tile_112': 'c-l42u?fR45QX6<OngniWr7=z;#IPV)Om&MkRf7s9z!Dt(x?!+`1BB0=tq1UcY7#)cLir(dqLOT-ZDU^WR)i9P^gSh*_dRR#MjCsHvV4q=`#2(<4h?zj}TUMlyWL4B`caN@>DdLmY1T*!v|XyysNxA&hlpEafz(zO#K1WBy2P',
 'tile_114': 'c-mtX{m<~3=RX4k9x#Wo7+%>Q0MUP#8AACBK&%gZ46B&efK{0?gffIfR57e#SOrqa@D(TqR>`mnBnDE+&<+v<sbp9U5@T3h-_Vf2Pzn;OZ+IXDR=KCX;RhQ7J5a2kzTqDuP~~cdgY^yn8GtIw8QDO#09Ec`mjJPVDmmm6KrEojl^|6h*q8@%^>eT)0JSnxEd',
 'tile_115': 'c-mvu{Lk>2=Rd=Lh6DB>lHq@S!yjf4`GKF|PkqAydxj774IpVS2^448!@vL}JHX@$FbNS~F(||tLE?=6fIeBlE&(Jv<P(78%KC=?42^XlA3m1=kpOrYTLb',
 'tile_116': 'c-muD{m<~3=Rd=Lh6DB>lHq@S!yjf4`GKF|PkqAydxj774IpVS2^448!@vL}JHX@$FbNS~L054`kT~N%po>?qO906Z`2--jvcBOzLt`DtC(k87BmkBKQ!W',
 'tile_119': 'c-ke6Ar8Vo6a{Bf(vKinfgv?}1srm((qkZ+w5o~(i{J)a00l*rV>ICcOE4=)m;E6lM$AjzVx9P`63XEJX7)qkTj1<A5iG~zkn4_-G1r&k2i}SeT!}=9^fWZG=fVvy&#tD$$#SZ=bCyjk5rV5{lNXP+OLVpA^>3==q>iPV)U(n01FtnbZU',
 'tile_120': 'c-mtT{Lk>2=RX4o9<Ybd4FBv8{Ac*X%plKi@SouWKSMur4^Y;e;W)!_pzLE1tZ!iW2!!8(^bUp}41a)h8$%640gztJu%F>zeM3V6Lp>wge})HA413rm{xkewW8jca_|Nc<kzr+h1IV7nJcxbIB|szqk}NqE',
 'tile_121': 'c-mtX{m<~3=RX4k9<Yb882;HG0MUP#8RYp5K&%h^4E@YKU{&S}#~F@;RXqklkV=M+Ajtm#$lAg1gW(7BA0VrZp#})+fvnXG`xxvP?CTpE5*X?k<Qe4a8y-k8>}Tj_m{Z^IgN=b5XyS+ZhJTDem5&(?);IiT0IDo!WCPg(RJn&;0>lEU<d9DQv4AR9f>eQEV;;=a&%vqycBEFv',
 'tile_145': 'c-ke-F$%&!5QX7CL^3HvOC^n`5X+n*q|Fi12zIWGUcoaY9zcS{mL4Oul^{Y2$vUG<@%ZLVF_T5$H4WJK%|ChMKJbYt=5^pXqlqutt|=(3rJ>0^Z?#^~ndQpKEIV3tD|Z}QN=a26H%*67|J>pwbrs+w?K9mtSq_PLRgIDQuy+AhMMwLm&*W@5B&*(XjI8|vp`AbB',
 'tile_146': 'c-mv;|Ia`?%$)=y|1mQBM<xF-GyJb_fRGT?01f{v<^',
 'tile_147': 'c-mtT{Lerw_>J?v0y6zTp8o?j`hY$A4`dnw0Z5ob(f',
 'tile_148': 'c-mv;{m<~3=Rd=Lh6DB>lHq@S!yjf4`GKF|PkqAydxj774M2&5Ad>MPP{kg02_V@ap8zCR);IiTXsiS2d@cbZ0l%yyDg',
 'tile_152': 'c-mtY{Lk>2=Rd=Lh6DB>lHq@S!yjf4`GKF|PkqAydxj774IpVS2^448!@vL}JHX@$21bxL<3FIz73>l~vO_)rNUp4J_|MQ-2Qu-w1c(FxHsmY-',
 'tile_153': 'c-mtY{m<~3=Rd=Lh6DB>lHq@S!yjf4`GKF|PkqAydxj774IpVS2^448!@vL}JHX@$FbNS~fg;Wb5@-AeG;syH1d!~IPXLlD>l^+vG}eJ^dM*JX0cwmh)&',
 'tile_154': 'c-mu@{Lk>2=Rd=Lh6DB>lHq@S!yjf4`GKF|PkqAydxj774IpVS2^448!@vL}JHX@$FbNS~L6kTnNSyH>(54ma5<s#;J^@IstZ(?w&{zj@!E*@^2>@ENJFE',
 'tile_155': 'c-mu@{m<~3=Rd=Lh6DB>lHq@S!yjf4`GKF|PkqAydxj774IpVS2^448!@vL}JHX@$FbNS~L6JBkNSyH>&;={lC4gjyd;*YMS>N!Vp|K9+vgZ;Y5&#ETLxK',
 'tile_156': 'c-mvu{m<~3=Rd=Lh6DB>lHq@S!yjf4`GKF|PkqAydxj774IpVS2^448!@vL}JHX@$FbNS~F{s5ELE?=6fIeKoE&(Jv<P(78%KC=?42^XlpFfuXkpLE}V%h',
 'tile_160': 'c-mt&{m<~3=Rd=Lh6DB>lHq@S!yjf4`GKF|PkqAydxj774IpVS2^448!@vL}JHX@$FbNS~F|5QHLE?=6fFZJiT>?mU$R_~FmGuq(85-+AA@y7WL;?VbFmi?',
 'tile_161': 'c-mvO{Lk>2=Rd=Lh6DB>lHq@S!yjf4`GKF|PkqAydxj774IpVS2^448!@vL}JHX@$FbNS~F(SknLE?=6fFZSlT>?mU$R_~FmGuq(85-+AA^2PZL;?U^F?w7',
 'tile_162': 'c-muj{m<~3=Rd=Lh6DB>lHq@S!yjf4`GKF|PkqAydxj774IpVS2^448!@vL}JHX@$FbNS~F)B`iI3q}$@gFe6SFlR}$qxAhAi1)>;XgxT9VjNAOMplKL=chQ',
 'tile_163': 'c-kGwyA6OK07cPjOr$ZPH8zgIDsBRuE4YJ0h@E3F0*MU;@%d>^b6P8|UWn*Ek&CrOHfM`WiSF|ane(@>Q_a9ao@O=<AA)agkw&wM(oIR+jSu1hj(jPU',
 'tile_164': 'c-ke&u?>ST6h+aCkoYMgQP4zb7{#k(6aQ3Mff>jUamg5rV2Q>B;>9G*(baqHAhxRzDV(B^_7?Ry_sB{Lr}dC6KMNmryYM1c-=yk)pK-h4`1q*(jP9{H#Co?$lx|$b(L@(tJOD5j',
 'tile_165': 'c-k$@u?@o@6a>&ij!a{T!c9cOD6Ha5pvwx`!9#>}8G{j!(oi72ea5=t>FZAau?qf+fJuG`@k!7oh$(_%AX8(@k}c!Y&=h>Au6W(<m%kXso$a}3`dMda6t{JCF1{fOVo;q=vej=|XP0SLY!9*aM(6',
 'tile_166': 'c-l42F$#k~5QX6<Vzdyfgpejj@hYCg87t2sxk4c3Ch5`&X;LhX`*v7fu|LZPyH#)awFcid<bn+w&rrg;owawcGPojf#Zh`u;>DuG;<vFLUZN_wKDQ);=>LM64~QN`l5bH1WpNNk`K+(3D4YApigKmm<|+UBo74%t-eS%',
 'tile_167': 'c-l41u?@o@5QX7~toSG*xs9B{qj;5U0;#e>W^jfGWyW9xq%;(WGsoGwf?uak$K}rWUl}@KJqx@BdCLHvl2n?&Ls2C}m5fL&k@!l9#7noWKBqj+H;GLpWq8n0n@ak5r;c)*yDVh$2sD|<R?}r5%TP&~(WR#wqf5U$7+pS{mt)?Us^7<%-dcHFqE<DccC0veTm',
 'tile_168': 'c-mtY{m<~3=Rd=Lh6CmxlHqlI!yjgb@cM=id<=W)8xEK<6x25`yk<B6B)>B-0LeXIvI9)6z{zF=u^HKbCaz$Y0FoW@2|#jXeZzl-#ypTs&m}-40PcG(Hv',
 'tile_169': 'c-muj{Lk>2=Rd=Lh6CmxlHqlI!yjgb@cM=id<=W)8xEK<6x25`yk<B6B)>B-0LeXIvI9)67-bV+GlJNRY`~CR!7c$LJLD69<jVSn{|t?Jpb&p90U`lb19Vp',
 'tile_170': 'c-muj{?G84=Rd=Lh6CmxlHry8fj`U)q5K6O_!w5P?>Jz}5XxS`@QPtI`w51x4B_k?47(Wi0LgZS0wB4X;Q)|qU}yl6tH9(a8y{N&#FkG0vK#9g8WI@W{xdv~VxRG!;Rl=igZ~Ww80#DUGXMZ8jb5M',
 'tile_171': 'c-mv;{m+058UBOFx<&-K*9k-(wgHjv1wiEd1O$l=0TebS>H',
 'tile_96': 'c-mvG{Lk>2=Rd=Lh6DBplHq@S!yje@`GKF|4~#ru&+wtX0i+a({0}GhFfahg4kU5~5(!a*EP|;L*)&X*EAXluD)tT!U(m*0MmYJO@gFcPu3(pdlO6I2aB^jR!+(axI#7Crkk2I$Bmk1d{gD',
 'tile_97': 'c-mv;{m+05b0?va{}>tmV<Z1CGyJb_Kqevj0S!qe>H',
 'tile_98': 'c-mv;{m+0O=1zi<{}>tmqmqA^8UEKdKuCyc01#a!>H',
 'tile_99': 'c-l42F$%&!5QX8l1Tz+*rIIG65KB)H((Vz`2zG9zSMUrQ4<KR@JCCuol^{Y2$>_`=TkPZKD`qrjye15L-Ri&aSa<S&GE}oh)^m!Oom4GRp*DqxC=%~qQ;CZ-kvK>biB_7(;IT283X^p1bC5LJ4o+oDcZSNE#tfBLS};^LrDv$T?SfnpyxZH=si32+J};B4!HN0;c7s^X'}

DERIVED_LAYOUT = [('belt_stamp_106_0_0', 23903, 48),
 ('belt_stamp_106_0_2', 23951, 47),
 ('belt_stamp_106_4_0', 23998, 51),
 ('belt_stamp_106_4_2', 24049, 51),
 ('belt_stamp_107_0_0', 24100, 15),
 ('belt_stamp_107_0_2', 24115, 15),
 ('belt_stamp_107_4_0', 24130, 17),
 ('belt_stamp_119_0_0', 24147, 40),
 ('belt_stamp_119_4_0', 24187, 38),
 ('belt_stamp_119_4_2', 24225, 36),
 ('belt_stamp_120_4_2', 24261, 36),
 ('belt_stamp_121_0_0', 24297, 30),
 ('belt_stamp_121_0_2', 24327, 40),
 ('belt_stamp_121_4_0', 24367, 36),
 ('celebration_guardian', 24403, 78),
 ('celebration_willy', 24481, 55),
 ('collision_willy', 24536, 256),
 ('eugene_bank', 25025, 32),
 ('final_landscape', 25057, 857),
 ('guardian_source_bank', 25914, 2492),
 ('kong_art_0', 28609, 32),
 ('kong_art_1', 28641, 32),
 ('kong_art_2', 28673, 32),
 ('kong_art_3', 28705, 32),
 ('tile_100', 28737, 24),
 ('tile_102', 28761, 31),
 ('tile_103', 28792, 43),
 ('tile_104', 28835, 41),
 ('tile_105', 28876, 46),
 ('tile_106', 28922, 77),
 ('tile_107', 28999, 31),
 ('tile_109', 29030, 35),
 ('tile_110', 29065, 19),
 ('tile_112', 29084, 58),
 ('tile_114', 29142, 61),
 ('tile_115', 29203, 6),
 ('tile_116', 29209, 5),
 ('tile_119', 29214, 54),
 ('tile_120', 29268, 45),
 ('tile_121', 29313, 67),
 ('tile_145', 29380, 63),
 ('tile_146', 29443, 16),
 ('tile_147', 29459, 37),
 ('tile_148', 29496, 9),
 ('tile_152', 29505, 5),
 ('tile_153', 29510, 5),
 ('tile_154', 29515, 6),
 ('tile_155', 29521, 6),
 ('tile_156', 29527, 6),
 ('tile_160', 29533, 6),
 ('tile_161', 29539, 7),
 ('tile_162', 29546, 7),
 ('tile_163', 29553, 28),
 ('tile_164', 29581, 39),
 ('tile_165', 29620, 43),
 ('tile_166', 29663, 56),
 ('tile_167', 29719, 82),
 ('tile_168', 29801, 29),
 ('tile_169', 29830, 34),
 ('tile_170', 29864, 47),
 ('tile_171', 29911, 36),
 ('tile_96', 29947, 75),
 ('tile_97', 30022, 17),
 ('tile_98', 30039, 14),
 ('tile_99', 30053, 65),
 ('tile_dictionary', 30118, 508),
 ('willy_bank', 30626, 189),
 ('player_direction_table', 31015, 16),
 ('hud_mini', 31114, 7),
 ('game_over_pedestal', 31121, 32),
 ('game_over_boot', 31153, 32),
 ('hud_title_1', 31220, 10),
 ('hud_title_2', 31230, 9),
 ('hud_title_3', 31239, 9),
 ('hud_title_4', 31248, 17),
 ('hud_title_5', 31265, 9),
 ('hud_title_6', 31274, 11),
 ('hud_title_7', 31285, 5),
 ('hud_title_8', 31290, 21),
 ('hud_title_9', 31311, 12),
 ('hud_title_10', 31323, 13),
 ('hud_title_11', 31336, 20),
 ('hud_title_12', 31356, 20),
 ('hud_title_13', 31376, 9),
 ('hud_title_14', 31385, 12),
 ('hud_title_15', 31397, 6),
 ('hud_title_16', 31403, 14),
 ('hud_title_17', 31417, 9),
 ('hud_title_18', 31426, 14),
 ('hud_title_19', 31440, 14),
 ('hud_title_20', 31454, 12),
 ('guardian_bank_0', 31574, 8),
 ('guardian_bank_1', 31588, 8),
 ('guardian_bank_2', 31602, 8),
 ('guardian_bank_3', 31616, 8),
 ('guardian_bank_4', 31637, 8),
 ('guardian_bank_5', 31651, 8),
 ('guardian_bank_6', 31665, 8),
 ('guardian_bank_7', 31965, 8),
 ('guardian_bank_8', 31983, 8),
 ('guardian_bank_9', 31993, 8),
 ('guardian_bank_10', 32007, 8),
 ('guardian_bank_11', 32408, 8),
 ('guardian_bank_12', 32422, 8),
 ('guardian_bank_13', 32456, 8),
 ('guardian_bank_14', 32506, 8),
 ('guardian_bank_15', 32592, 8),
 ('guardian_bank_16', 32602, 8),
 ('guardian_bank_17', 32616, 8),
 ('guardian_bank_18', 32660, 8),
 ('room_data', 33057, 5647)]

# Engine code, tables and music. The music is not cleared for release yet.
FIXED_SECTIONS = [(23808, 'c-lK`Fr5Jc?$&WWV{Z2cQU8uPOgveq?5BKMupfxd-drc}@gxH-aMmmKz+uOgib4D8uCbK=`*T3M?w`sDQ=o>oz5wyeAi@'),
 (24792,
  'c-rIo&+wV&Kf`~91Lm%ZlCSF<{xCCy*Ef9NW7t#QaKMzIpuU0OHN!zy=I@Mb4T{Wr*d<(<JLD5w*;m##{AXy)YqVr~E)m-1%V_PY$auBMmvMcAFEcMg43M;9_|V`E7JCoGbAWgS5O;R_7V_C2_|Nc%nZMva!v{Y09SxDprtB4s%bD0ufC!F;<qZ=#KJYUX$R~W@Zj5C4z`@wopv%j}KI1>b4>tJ+{~7)<Hbi#%GHz&)XXa&(0NKU<qj7nIZvzxF^8xMlW#k0f#|6Y3y}k?p5A;(F'),
 (28406,
  'c-mEsArb;H3`PGev=fO$_6RGHmB^JGqjF_sBobMfBOog|21i&~Ns=nk$^3a~<|XW{?LZhJn?_+~Bjz%PPOVk{lebYy16Z`R!iDJY;pUq}1jLb39!l9Z%~_@;|ItI^F7gD<bySlbE{lDowIhD7`Ve_DcdYrAE5b`Ydg$cGvGf__@dL@3I9m'),
 (30815,
  'c-pINYK~^I|HCjlI;gokni<S8ZOM;jv2S3QA1%^a02FIrm=gV|wGJ${F8WhjQZy@&H81*X`&O{n(`c*Ca<JIuXtS>PXm&8`d)HE+*bjz>(aAln(HvlP6M8$r>W)Tl>MM_C1KPGfdS!nz(3BrQ9UT)|fwF%X4n|Lzm<!gsGP-=yIk0(3G2T;>qB()AbI}e{V}Ry;VAvC_HZ2J3=CWu2Z+cC^'),
 (31031, 'c-jq!Neuun48sN`Py(e;3MEhiW2aOot1W*#W=v14T(!8h$BE;Eo3}2X-k>DX?7*x7VT1~mh9fQZYt&K!f1@}m=K'),
 (31185, 'c-kxL@4T^p-OP^4{)~S!I;Xyy+L`oIIn86?vg-%H)N{)Z0Cam4R{'),
 (31466,
  'c-jGM0F(dpdH#6^dJuXcdMbJ~dOCVfdRuyEdVG42dYO8qdaHW5dcu0pdfs{f0087L<Y45G<bd(u@j&vR@&NN-^T6{U^nmo>^g#8X^#Jx@_Q3Wa_rY)BZvk*2a0F}4UtO-sUtQ78UtJW^Bwhd&b2-`'),
 (31582, 'c-mv^II%E}0RRYd0#N'),
 (31596, 'c-mvkIu#$w000La0rC'),
 (31610, 'c-muhKX){a0RRWG0y+'),
 (31624, 'c-mvya3((X^NHX%MzISH04pQ~&H'),
 (31645, 'c-muJai%(s0RRZG0#5'),
 (31659, 'c-mv+I-?)Y000EJ0cH'),
 (31673,
  'c-jrbJ5Iwe007Xq0b~^^wzmoifdsSdATiS$U=LL{#0iKyu~cfV1LX)E!hqzzn<j-jAO^;4g*QC#<3Ap<8=;ZXXrX_Fxs#@@3{a*K_8@Ij*^#oVg>8g8NCzu-s@zKWrS!1!$I357SjjMmIF(UX5vVxjDHkc1X~5e_xrL~OxV<24&D*?e2eiw}U4y%tbdYy>*)^yi;l3t4<b96!2eKc?CnR4myJq^8>&?BMPy?8maig$ps0GZfxqU}2$4*fPnS18$1o;B{H|odCZ@8bJaErs7h7%Sb505B*<G3cVrV+6C!ed<|fYJ=7IY~83Pe&j-r@8>yB{lzFQ9B0NS&>G6BvyTn'),
 (31973, 'c-mv?J<%V#;f!${0{|Ic1W^'),
 (31991, 'c-muN00002009'),
 (32001, 'c-mw1JmnO}000If0kr'),
 (32015,
  'c-jq$KW^JF97an@7Kzv>)dpy?^$1b64h8BH6alhys9PUF+5<>8poA`6djd)~&`64Zeq`)AYsPdky?IMDe89tdA1)sG=Ker_;yb^(3+cC3)}5q6(m_%$%OHzZ)t#b3rGuiNkXK_+@u)~t^+}C<V(s)GCOk~nFcCi`VH&w+t*$$L7CP(o$3Z`XUIiVGnne9jnUR}|&QM`+Z_r@YU{Y^Bmo}+v<TmXr6*lYbVz3b`@wN^&9xaJ>T{>2|Gk3IeR5;wbtHFH&hrC;t@TG#^9B2!ygR=nA!}kFw0P#=<h({nSu-ib{W5RYM-!;W9x!sLykMn(#|83X-=Z7YLdVTlQEHPRMi7|RBRD#iap%F%xz20J!ax?RyHEWDAZs+<z*x69-=Klo;g3+>tGP{xNMrDQC7E>(rmO=Jr@gh%~<^Ht!>Q9?$|L4cAdFY=`{{uqA!CC'),
 (32416, 'c-mupcVb^G0{{xf0@D'),
 (32430, 'c-mureduKz?-~7ggLCn*EIg;0N=`ZOoMz%VBLD!ME(){'),
 (32464, 'c-mv}II}Od`^3K3bwK(fkmkrdA+hcR&xaE%A5Jo5o;vX16r<;Pw!ZTM0PrUkjs'),
 (32514,
  'c-jF@0I~l8j?4#N7_P_xugI~m$biqt0no^RugTc3$<VIK46n*;u*z(%%LcE@Hn7V!uFL_i%p0)G8?Vg`u+5E+&IGT{2C&Y=kI!ST&jYZ}V9W?CYX'),
 (32600, 'c-muN00002009'),
 (32610, 'c-muJb*?&&0RRZY0#g'),
 (32624, 'c-mueKld@V>(s~CwLtpAsfBTDXHOh>f5PGYNrm^P1OzWC2woBZ0Fb&AbN'),
 (32668,
  'c-muN00Kt_FbD)<Lm*aEWk_T|04Ze`bp|656K7$kBnCm4XtJ@8n3A|_NDu?V?-IAt@Y2*$#{ve1$byQ3#RX>yeigVEGBBhSb{5V7($@-wizJIc+T?&_W=U3YNRfB3Td{ZvbMgJ+!eYnb@M4(3jYSM7U<**@dWl7Ga&cgBY;jx3iW1>s1`KedsJEDfSxAP3S=5e&S)!hWSsIAtfLIa8SCM075RzeK5Vd1vkf>*6kOpEoAXWtORpj^?Ss3{lS^x7hvK`=OWCyZ2fNV}6n+wS12C{j8Y+fLn56I>}Ak4t>N0@;fh`E567l;LbSQv=KfLIcUWq?@z&wrQdxayqhs_KsFxz($ycUC{G`Ch|V%U@exx1era-Gw@)`iT0Z`ht1@h-z2}'),
 (38704,
  'c-qx^eRLDomH3P#k1XR4NhW0EIAKP^CKHigFcafwr?wyot(vkw20~KEVTIi;38eX*IOI!~F@t?zakuTJkS0ySSFj-_;59<EvBHO@wiUa`Vs>M|4&Y3KXryv%l;DDm0W<#HH?o0rd-k0DZ`T~@&AW5oeeZtX`^0SZ_g7^7UYDA5Cs*(brP65_-7nerbJ8a6oJ8mgaKp{Fu5`j1)q29$&`#>nR6g^5yLn_1C?7fiKzaB3a$-M!vQgDjt+K<9t5~ukF<qTbjiyF+6gCQ%yf2r3!1pu;KfAO~8=h^}hAY35P1{lwb3fJ~zi!fo<p<<Hy&tI{tg4P82s5c8bo^N<c$_CZL8{1+?)ks}_(=3kHtkVtMs&M9-2)7aj@iUODeafkc?B8t`D-fW)YG2=kaKuknH=Ha9iHe9SwkX+%7Vun_)Fw;4UxL8n(_y4i9wbYqGfD4kr`dj>ImZbY1n<0&D2d^@A<~e={=`Z^Cg<_%!yzaFG$6lASv`q62D9;VW$o&BB3s2=MRx4OE#w1hDxYQ+=eE_zOiXoiE9iU+^58bg2x3ARj|#cEy(Tu!-wkB?(q-R{O%{Ws@CpTKMY^oszftIHl2S)N*FqR`GF!%iLR%nD56P`ve;?GWVRw^Ce|yGi8TSRMDd!)bU;eZSG-f?tPjJ#{6Nm|2#B}oOM86@q7<+adL=qVWOZEzH<Go{nW36kLd{`y(a$StYil=@KZrg2@Wan~9=2JquWibk2IY;k9!1QkEv?;v2t?;@=(?{|zOq$$6I0&6Bm7b+NErd4SRiv@P&Q2wv@Hk~W2cY?bs3wctjV}@GQbg{bE9)heZLXlIidHlcuCjamrl#MO%$=NQBtH#X9jRvkfwO=Ch>|vc`*%d!%S7`pPl+X{i@VC!_C?{z&D}A-V6k|3wHqEcMvlH0T}9{K!#qEKfGnD3+EO|5u~Gzi(5&2m|rBRy6%fxgY4`ST`I?=0~DpmP^}cDT_eBWWdI_Um6-f=BT^H^8eDoZ%cUbtsj1F|gHQz|c(tpzG(pq|1g5+~C@&gKqT)3$@Rc_4Hl?UZ@wk1P?}$gx1YdKv;3tf$Bk)0FZNh0Z{;qs&!YHgwv;mpG$h=h%g<g(Ka@et4N-p<ERY#}?)*Yqt9HlUQ9!+y#I%U#E^<?(Yu>4QkCg)cG&;GnLNksn3oi`C>g--dgUJ=t1Z5?&nDicO-Xqy0R)`0Vj+27vgTJ&DI{iAL2`E4>bCikIlerQ|pI6Q{2F>on7KeY&nrmGAs3U71m+EQ*mtt~3k7M0yuR5rG@iz;;*D*MuxR*qD!dU<UG0nVU#1XEUE%8&7sp3$MEyBAccU!U8(T^%@iczadf*GBjg)}@?0P%IGR86#%Ji%!3C`-1rGqtt@y+kdp(RSl;v-5!&%Tk@Z`Er0=?qua7$VivaSKv5x|xwEvq_MgkUHlyYLl3KnKmTyii-~65Bo6&N9rIa941C^x|r7w!p|GpFdVkbETCgwOjbtiuR&g4_rjuh=)2*<V+)3A8iOE&xU?J=MwxYD<P5t+o_z&i)F!)DLg(Gy!B-@jAa;r^XyKh`ucAu&b76t7MZamA~TSg<iyI(=#fo`EF~mQcg4h}DAK0+6x;H{Su3A*?Ms@bo*N%?Rtm9eCy)(EU3Bl-z+&y94?Hf%H3Z%WY63xhuJ=w0!D}yjI4VkG`1ar_$Kh7JS@A4HM>U%-_l|!@gF588QzCUDd477j(^IalbV;Hy7-!U!(9>G_<ehr{*;<+T`xxub>QUhfRCr$z`u>+<FlEU-xIRKQ{ll7rj6KA9Eme>gU`-sobxn!BtwKu-Po76}A=3kD2(O1zRrvXip4=UIY-iWfHTH`9boj#S+6HP;$u<X)q4K1T7dGj??@L7VM0?u@2T;mb2?=>@p-C93zqk<&Ssxx$b(p{U_+vtMzp8T1)j1VUWw}i2~QSH5W|8e9aH(7h>{IEIy1VTCh=hux==3A+#NmOP-T{`m$T(mP!>pgO=seuqarWT+t0*K5K4;HCJ;5u(O2h*n2yTTT^NLMAnCsVegxmePNxJzUc#Udkg=lCwQWH7hUhQU|+)N<;LAK)@H%x;TV}b=rYO;yX5x)gh3F!UDs^bqY-FriqP0H3%(2=*Ljl%Bl2lKT8p>g<M$T9VH^wVknAd(ySX}%;XVz-dlTy+FXP+So5Y?V^)x@r6J)daPXmedY8Lyrn$122lVJ_%Vf_4h(?aIOmwGMO4Oy=58S1668`1Tj&D!0gtxJ;^)scGnsy{}47-JanT?B2DD-Nd4ICfB;^*i*Kdm?)`6gVQcp^o_h14xhxzdY30%WtT2r(6q!-!m2B6qRu&Jhz*b2qrSY<4|(h)OpT)wc2S{+nlo!bG!6l2n<9r(gpD=d5}EQH{Fd?I7a@vkjN=^`?L_P@6rpT6`>0vQ|zXU@t?l@cRn%$hIO0E3-G`5X{+J%BBPG8W+7o5_Mwa!om=c4B8_Nsx5#L870Bq_^+bB7$iyeagZ^;rjA;l&QdAFC6>B%2k04<YW<ZmltIxIGr;QMQ+M&+FZuCTm^lU6AYBAsRMLH*#NUa=-__=6(+-2rY)c=5iUCPR{F+N%k0oWZaj@}=&nMbSS*7|ku@xdp?pQtYZT<T;Du)1`xSWTyX9~tJmVT~S+KlBY4Hu`|<F%g+6`Y@_`9GEr6<!|d_<YmMj`j81t;|*_`)artC(VEM^Cj!SnXkz%=dO8Naa|!H|#x7Z~HUjJHB><0^YQE8vkB$$%mt6ABZjpO;cd@n^_ug(M7soF1@9yS)yIV|U&4aLAA_wJBH!}eW+y)5@|J&UqfK2sNjO196Tk-D!;Jw{c(D4qkA^4LY*a7ZLW2yyLaSSi=fZfyBm$1DnotwXhpT8$LKcTxVOK}!##C?AcBhC`w;Rky(kw3PlY8L0-vu+mm!#%!P+|zp;-``X9LOH;B_a19*6>R)N7}vr0^d9XXx8;36lea;Ww{sgl4>Q4*C9pHKF_O~Q@!JYZofx}I=w*8*gia2qy9%ZtU!-eHNY;J3G!3-FjM4B!QlYU?Fee<-B@cr2KsS-C;%vIAXAMOnsViE~RH<Xmi;g9dB}0o*m0dTM4i<?_k!YEY*|Y~a)BsB@*nmdG&mC(B=YH&XP69_1q~v^|0@|OmjhyvkEl|LE-uiJ4Or0iQLa*X3k%Iggt+!^H{}{pK{yqG$hGJE8LOBYgfJ9=hR__cH;4_|$UhoWRnSP?!a|7~7b>~v8=8Vo&$&;UaEND#%l?fH8R;Chq@;(H5oXX)(H70Th9g7>_B?%Q+2B8C-@&w*Buxef6e4xA%*z!K&wZSJXjU~`XVp?2nhpo)-(f1Bmu&eOs_H#!XKwgijV)udub$$0gH6+%5O5GC`+1I0Ai_twn%ETXOC<ZJtCk0@Qsz|*OUeFNzRrIuI&5xcyU+=E#qRI;n&8Si@IsK$CL2~rt?~s)LE0XtxM?bzpGVyzjXkt36|3744ZFDYov;kHHT^LmOMlBUa_@fPAL!kVt$}5=iBCaqBlbsW-Vs+V<qsOKZ(KjeV^y)O7xX(MI3I$DcMyH{wFMZWL)PT7gSsmy+4!b}xJ=qRuWou5t7@ZG2TY9a#wz_7b4H%5YtNOB6y*^_`W%T>3Zlu~9(+o?BfRcL}U3%_ZBg#MhjdrEc{#hg4)oA%cBV;?2V*KH<kNn)pM(%VY*W1W}DaH45SPT7av*mI#o`XSJ;#W!BsYZUa#Pu~skdiNh!Hj~zK>3R7;!t^nKi#O}9jEv5y^RUA59-RsO=|4q6Z^dKkN1iRqpI&dxR;rHpnDq&Md)l#>{YY6Pw!RD9nnw1u=Z4AmpO4+TL=3=e|5T%?rV&`9d_??5io&KGqH}3J^`|pd6=zAy#dJb%zbVKz63R``=d`(0={Ne+<6Yb2c0hyQ2js#9mCMge&SON4~%y_{t37r!=QqJVZ=UtDXxBnE-6N+-KE4$^kf{t;qh9sB4^|pJbat17`eH-G#g7eR0pWkur_gzdJlBXXZgNH)YQ=r`Ai~+3RlI6TaOI1C}D#By2uYgE`~#pk7y$6j((!C7^KoQet|{w7KtK#QV@u3z!AFL`w}>aoU(yq>pLzXAux<=+6OP_l~N(#CG;J-eE^<$8#)J|77Eiuf83TDG$D4g`%=@$2p&NXx;7E^eDWN>&+nD<TU<J1JtsAVr*bOT`U?{3So8v%Cjsqj4Rmb?pf$9H9F6(MeI~8SE0xx!>{eTUyOBkE6Ta?`_LT^l^-P$seYq5o|KDEi9t6&B|Duu5qeG>2Kd}##_{2WuJ2Mm=&0oo1HEIjO_Wjz(Z)gf0=QcGdj*U&>>HmiABiinct)ojFUo=)7X<K)+4TKG>X<-xsXf_TZw60^*en6Xv@Zz0-xfa|HTo6vJ>P~LlzxF+$a(l<d{XTWxxu5M<%K(%T<i`E&usi^+13Q*LdD-ccKRKAX3TTJA%2z9xKZ@}2{b~mLNRYC^D%Je?gzxmFsk+bU_<nGRj5a^F<~q0Kx@!TqQIbyt_(j0Lcd;#i4Q1{qw`f%E4}^=iVu<tOs*bg(IJL-PyeOafNB&%63AjA_1Qc)J-Hyf5y1p4ptF)_@pG_1#4?{OOs1<jVxmW(lcu!?BtCv@fqi}$(FcwP1@C2a)#MJBPZ?r-5C@?ydMh0St<FiH^Zhk13e6m1qB8{+LG3*DCB?ep*STOmFQ*R(gZE^Z|V}<MoaK?ARe@KDXK_r3^?CfEGWRsfV%qFnD41=0caNWyPkV$XkZ+9Mg^fe(8uC__DFz)9~-?7cWWQk`vQ);vSOA{D}8x{1MH4B029wn`O>K-L7zrA0HDRCDrFW9QYG@(x<Jb|xm($w!vQ^z|VXyV>(O5N#AQ*+rYbt-F8t!$c_53f+hBhcj-a*3a7tIW<^b?Dp!P09J(FPr?_ubTK@HjyS61wR0Mg3G*x`&W&iwR>ihnh#$Zbt+BH@SyZ*>MBkU0`jt2?XC!2YpmN+UiHB$pagKiH0S`ve$`YfnD~DM_TFv^!qIRxCpWL51AK;ozS(@0oXU{jrT`OgfPSlGU3yc~oQ~=L7D>?ts<lA27~LuS4a)ZcWkYT*i8FVoqYZ|_4>V2Eog4vt3BY$N4H;_3Qy#6ipt4cUWYcSF-SUq-=9@B>^5F1O9@jX>`e~crlIO?MQ1;QRL+)*o`<uec4!90-5BVcN1X2)Y8K~5HNBie~NMU|?uV0;hJdQ4)wxG8ouh^gxk9Q995BW<=VBItfLd}pDoYH(TMt)9X^DOv0d^`{3LDYv)7(o^pZE&96ChblXl$^nu=(tZFXbSf?(U*MTfhPIr0sdiskj?kQ!4x<u%BSOt38FJD$|DD2%>C`=tKf81#sn^a=hfEGtY13r6$m3e@T?E2PGeuXP&7{FbjDHrINfg&W9{B->=E;Y2&%}8ZS<K^OWh*EjArR9L64S(^E@I1`?Ck2DDCVOz~zW^XcJ0ET{brCv*zaynJ@RWhZ_Qlgt7N2UQA(nK@c@)gJnJwkv384M-(P9uKi)vZRanKj;Yu<J}C&T=S+31txYspX8H9G<#+w`7N6xm(1V|A@beA+)cx!r9q<9{=37?)1no<MU;U{wM)&wE-SgxPe!AahIXRC=>+HpKK(t402(+935+TfatyU%<eccZrXge?>4XW;w{veg*_}nitpiAzQ-<4hh3gu7vYhmL1wP03!S}dTkZ&C)7Mq|UI3H9C(wqmXJLjgY*3`8b6;coLmHM?U`U2;hz03a?J2rsIO_wvDjPz-23x%^;q`Juq;%xk?$tS1)lRbI!G*Kkqs>a-?Tc~#FS6aVh&bA`Npnq+f9)*3^9QsOb#x+ezYHG@1Hutn(A)uK9n9L^~*)cvR#C_e~R8WS0CtoWd5Fb1tmUY(U8&oIz+pCZN$IR#@CoJmR{YGK*RI#RbLTF;$20~D|6c?Yb~Bi87RyUsuwQ4;%X?02#l(sEw-#Q<;$C8&S66G+B^kmFDwuEgRBGk6zOKlei5Hsxt45ugh~jcxvgKry_}Wy}{+`}9um3NNfNkX-vvF{CvtxjYge3`mzZ^N9>T8i=l^vhzk<@<#y#91iaa<&EfJmY+9r9tKVANr0yKh@fkOw!7|d|Ms8ejr8x=vQ~QfIx;IYU0TKJ>6b;sJ)4R6$~(Zo4(6*`Qiq(}z_3|bX$NoM1xbQ3I#WV!kBJ*f3-GC+0T3x;?t%6_qj@r}T(8#R3c5gu56hX-P|V$l$V89yPF`-I8x_>kr9|0->}bMLfLyNmdP-=QKxpme@SP(@kH8_V=Bv;hTt-|ND1$;*4}nF)xag{8&_qgGNZwPL!8cL2@c^hOPk9p)sz$06FRrYaR8vNCF&rG~{bkNCA}|BBJEk;GNCU~(d<6+L`P4r&3yGW(PH0YDuH<kFo1wzd@)bBuHMB2=8g6lOWr9R7&`Lm9n>e476X2d{j@+dOB%l6fn;4`rd8{RP+z;JCxc(S7-YlRwI|l(Wp?~PK;4N{GuNVtL1#HOkf-T)3t%NR5D!{#vizFu+%$M7<s8c*zE=YB?n*6_Q)-Dl~OYjy{xdmAhM5ZPB7P<bIA2y2MxE{mdABO93bS(V8xTfs<&m6T!;+?$<k@(FJ;R)8DPN6b<s+~>q1v^45RegD@K-^X34_;Wa4$gBPS{*Slol9#0&mmgSI)a^|PJ#B&jA!YoY&xx_kS1Eht~4(k2uXpuk56mi@Rn*$*TNGmoW7-oGqgY|!&=B0@QTJ;kPxbAT?>)|pwM~^QbQXwNKbnVEb>tgH_L-cSVQWP)WUgi1B6q1frl^j1djtj4MlF=MPq-o;D5x&ajmK2&bHEq^Y*V=X>7pGd+4$Ody&Uc;ITVB4yQ-HcBs4eP;!aW6PHb`F?jZI^E?&Y6P~z(_aqk-dDbwmGW^-rVlQLwZ)Jc&4C$jcdL+5T<q<g)W#g0gkTG<v3uR$zkDS#kyILJeYaDzAO6*ylnB29?QRJ}~dl;~2Klh|3x!mR9pYXV|F>sf89(P`l%~sZ6$fm)Z=_fsfnYreH9$&kF0!6>0*uy{R@giR+@`Ud_<OibRvDWC3iNFPsG+>2N#5|mGxQh`Kdl_`N<no1ewjStidcg(-?at4#eZ39+rdtZ00G)M~du_@WN=j?1-BI6K7B7yX>&9SD1i0tUwK~3P)y}=BnHQQTE6U`8e`q%Gi<(iLl==w{Squ^vh}{b>kWVdcu1Wpi8eI%6IR$YQy#O1Bw>1L)OmmIm)q`H42wT)#$S-V`sO_}S45!o2A>T&)e$~pKYZZX(7Ds=pH=^xs!Oq+6c1Fm8Q1|O;Yy={S9tDyqZ4g-^^81JBGi8=)?Ls<J0%NHyodzy+A;iz|xFM$4%(v|4Lw=5sQWk=2<C~D<n-H=M%i-jbZ$c^CNPdcJBb7BYwfEk>f7TQaItQCcy}uEHubUxcFTFH&#)6;0$F)m_m=*v{)6T45M2LRZ`5PhmKUy`lOy|bXs#_tt`pf7`tiiG!v)M0&d<lxfCHadZ_OC-AOHGmjKNf<*?hFV|;BSStxWRsaE1;}L>?DAl@sQ)|ko{uFkqFrbV2(*CZ=DO?`aSUW$NBLP6ks}+5kdk~Ejr0@DFhmJ41`2MX~j6b<eQ~5;G97l1ujjJbB>aWcuWF0KdprfAVC>ag8ClxZu){b*#x}NW#{m?6!cLB?H&}7n^gxyVErthiFQqM@s!S$2U`L~*p*>`O+aMeppJ`ZdND*}5;TJP4&qZ_Bf0!S$Oh~KFDXWCz#=^!0*tJVksy5|R7l?p&FR<{3_lihT?Xlc`exqNB5OuUl;elxdygPo@}j)!s7y<;cuYR+zgypI-feYLNm$^x3VZ)0BwzKDf0Qfk{uO}6&Z6t_YA7b7H&I0yJv#XqJ$g^R`OiG(fv6{dz15(|_m~GFp8zI@qMsj52#La#Wx@LKM=|-c!^lP+?Z@Y%sx#a2T0g#e5_+y5{{=vy)J0}*Iln#?{wA|-PrG)Z8lJT~l_vfYLdGee(vQaaSquGIziSk>i~871`dmM0ga<wSXuthxC<5Gx+$gfS>mj59#4030ZX_fdTexeQ5ov~lNdi9-ssZ~1^$Gknc)S$?i*&At%e++C9AlqDmUaoq=_MeiY1@Tt3d~y_r3zgc=y^QUhdSB^QznFdtBJ06xmXMO?*Xa~Iw1sLjjr=_n$+sO%QlcP@S`EAW9|{8b^ba$e(y*GM65Z&86@Sy?1Ro3KFCq?K-QX5oI&C~%;q?=o`51qvmx`XVC3-#ub0$uDxEh-XrtpiAwdj=GURNKWqF+heFH@Tjw0cd8ITl72gqqK>RE>tr!viFd}{T{FGC31iy>SujxZs#0iIV+6H;Mv`T0<#x(u+ura?@-GiM@@JYO2@fiI9u>0%fm_C#Rs0UG<0{W5Sm4<w1K<yJ_E_c$(xpuS|_1v00x2}*!b+1%}h0>CJhaOu(@q7I*@eguVAg?ia(q>WNkB`rQwL!5=2&G6|`17HHYu&1(_l0j^6@TDLobmtTu6A=UH8UseeKw`aH<FrS44O3p%5|a4}JqEHzG6$QMIwD7vB5WMq#CxFa2qvF7_hpE_1sF*Da}Y-B(d3d0DFW%&qB{@K+YMoE;>R2FRT{fs!7rewr~~Wf^)2*c9!UEr{!LOy6#ycqhLAoFe-4!q)Q+e)f_)Cub-Wfr=hs@<=ve%0&w{g)st30Jlqy?Gd0op<_EqOAJl=BDsiT&zJsT)J3(fFZ_gRR*LexhQpo$>%Wc2U~X4-|k6-<zQVDP~k600k?CtAv;M{iX$%xEQ3V>Hz29?YV8E6)D(<)sI9?e{(#J?1?dzJ82>4B$(wN4doYQ%w*mnCTymMNlPsoHt2bm!XU*!uZ?W4f0sX8{`xX1AJukLc{@;qC?*jM}CO6pwNMQQ4i&lRy0AjK!x9pP|U7xiP`a%$d$LqvH#9*)igfO)mDT(>&e9*fVeWqlu$zv^iwOe`~YW)u$eaVwFp$&ZPBra{FtQG>c`L%GDUd$AM`%~aI9?2>lLqWtoZr%O-<XkRBigrzV?n+R?mK;@I}My%AXWeI`d|)#-_gY&|6b+zTy{)`43hXlwp7UzVO}ITUYaI3Tyb)&N8f^>?gA;oj=2!Z|1&9RyxZHu$pJyeWoU3@jHd@%-%Y?x&Q-QZYuGHwdR?^-@+nnCAWqrD`&q`xOw(35QUctyhSS!{ld2jE&OV1+FLVTvuOJlZsB45$|CRI-%GqP`xlG3cZ)X8##X|9d24{y7Ic7uvi}c#q4yg')]

# Loading screen, intro text and music, ending and game-over effects.
STARTUP_SECTIONS = ['c-s5C{_?-G42Ky1F}$sKCjU=f;p<t33ylBvzpXg!uJ9d6SdrnHVB&wq`3!G2C@#1rcq4{U1H@!FA^6}sqXLjAc;gRPNU-rQBR`1#2%%3h3}yfTrgtz@',
 'c-pm6QEMDk6h5hCG6<4M6-@);i4jRkx~@qnYw%&VBob*;2UBQ7p*!79c1Dw#VdkdUkQnFjKJMc_21J+_AxKN(TbK=HLk;wyP2$5s`jEw!KtPlc#Cq<X#_k{R?6POix!*bGyWhFHKPRn$<?WUWt+}q%`$KQG*3OJRNm^^Kj6O|vhmzj2&^q6DxU)9+pn0@AmOShGV-FAhx%Jq4ABKmAdw<+MKmH_XcaQER<a>I0+V9*Pf12Dn+WkIxcRzWisB42ql^l%kB@c$w&mMjJ=<V0=uj4QGlm2_>Uhltu?!tcZ-fFuWU;XwWdWEyAdum10X-#VPP$4QiEA2ve_fOtRySuW|-l7rr{?scw1EBYI>0Qs?x(vq~12Eg$HQV+4%;m!I#tsOZHeIKT(~fHeI5q(@#p_=buelb(Yv%0`KMlPFiv@(3bSs4Egpc4-;4o&nczYSAO~!0%31=1@W{<#<8RDE1gbV{~-ZDe$jsRU*tX#aZ%q(<V{P3f~*a*y<jOGT`#ZK6aH^-LDz(OPNzP8FN%t6s*SY*sBe}hA!au|Kbb1f^N3g?s~j7{Y5s_Rs2V((GCfL<ELMbY;YXMVwCRFs1$^R8DuJrqn$_hl0dZO<c8Ik;gvA>Orukcx<+vtSAZLhMw`ap7g<*u)6l3Ctxah>7LJka-JeWx}0mH5X7WEC(hl+c@V1NV4Ij!qprYffa^0dHu%Z=g2$^nHjJg{F;2F{+0~Bp*EDE4;o7TW<x1_*HET@Xeh=n4Q2NChGO?`D}HfXsg}2ko6un>3=j;%kg;K;^f3Udk*}U0=&^xDtbxA1uE#Z7;Ilei7*%S*C}&`bhHRL=fB@vh0i^#8%jW^qzI<sb0-x98CiekLf`Cu4n%ARLdX@58-l(No0n+G16)_#2aPq0DNya_}BBr0Js+F?lqQCSSYN$s#YI3|FK>w*y7yUJHU!QNrn^6_e;5_9VsJZx3K8hmhdsyR~*A8iZbP^G-%t!LP&a1#>83!LT{wkT^!)xnX>opFMv=sP3%mt1&<GRF)h;U+9){k?cYc^k;lkVc4m~Do?z|)UmWN{oHP(N-6>cR^OQWvS8+=~woZI$wUD)@3gzPM-S+W*#1cLcs#rTawDMw2%;M9jtgRn@NZx-H{0BK@cILuyPh<*TYM@iZTyB=4`0=$ck5MUfOhW<?(0aZE-&!-KrBpT*6MNcOASD#cT}en@%w@IV*iro=u8E_nzAQ2IC)4^0XnV=AYHDG89$JE6Vn`RrYjl{DJBd>?wO!T)Oi0>$&`*Z',
 'c-l)aC@@H1Fepd>(gHwMhGB_83Zqqplwp=d0+62ol@|cg4Ip`|LL(716UVMVlZikT3=9qq4Gsqy92mUZ>g)>4P2%)|89<;9#N8LS62cn=qhJ(_f>AIEM!{eL00O2O#s',
 'c-rmJKWGzC90&0C?k<<K`FBav<YFSdB!VG29S9+`(LqR|Xt#nC>edd0>LN{=5YxqTY@Ey>6`cgJ{tKxHTC77-iT1tFmQxOzp>Ze?Ej0v(tG_hGv9m*e!|%QOeje{V?p5bW0HL6lY5}x`_4m!>r^MR5b#2C?O<FU>wQK7^C)Kj{>LbXIHi?5Rk||1TaF1v+j5f&z+uiSdQmwC7pAv_FH1Dc)U7JAK7@m6-_Rl>Y3=7&$9Sf)j4%*P_9fspzh<ItH7`E(a_3kYoTB_-td5gf#uw`X5CeSzKlq}FC*+EmKu%P2GA2->M*c<0;ipa$on<Cf9ko=9L<P8GrOK~JIaYf!Fl}L+JhluQ^k#=X2h`H%<Qo>8JhsIpA>LaoK!|tZl^Caf!^oW}VU9?gvA1*FKxLi)Ij+0K{>ID5qL8e%~d?nzcZafi6z6(Xo5}$e-HH2B0_+zdzq$t<jC@@XEW1)%A)lgOzDbH8`knEG$P)wxHX8ppiiemw7K$hMOm}~k%*rqRrdjscc`u!*y7^z_iHJ=lIT7M|1mB=1xj<<*!*@v-Bnj=oC#vC-^%@`YaRE0rJ-AyzYMNw*cvVjw-Ir&2U@R20p$H9ZC@JMO}9aXv!H5y;uNH>gA>BfrPZhzgnH1$uRKBKSbJNk_{+=tKL3wRih<D2*net?Vk3*N;h<}5SJOfw5iiP>f>Y>b^|7uhY=!HsfxZj+M?Glms|$lv0(_>0Da16;VBWAZ-{QyAE03&u8=w<E5Abwi$A;lYexMlcgt4_FUaFPIt30=YFmh^$~XFdLX1OaOC$Il-J@ePDfH{gAt1KR1{M%mXHZiD0L|d|*B>KbRlvH00>u*vg^#wrN1AciOg;?Y7)}yW1F)LpjOB9MjNAoz(wUe*qw|a;p',
 'c-lLh{{Qfa|B4Ia1%nTq-SuBFI9_lwn89#BkimhGf#dB4J_a$P^_Ty>lZdZuYHD(?7Wl`j@Ih4J?Rq2T*vtRy*x5LazO(;&cG&_(0|t=X?~exs-k!WF$nfjz*+q&Bzb+mQSa|iUbF3gE!&%SOXQS6y1@6;-X3rkZ#{x9gN#LKI1egMvdQrM+v%+Pd=t%}B007=jNhk',
 'c-m8Bh<JKckb{9OVSTxzz@Li`b-XVBdne&6@Q+vF+iOOS2b`}h?p^+Ol7UPB0CV#a=>',
 'c-p;JJ8s)R5GA!FWeX}~0|r#uvWqkVc!b0Vh?GV;cdC4Y96^2DxXuv_sAOZnRZfs12vXz#si@W&*+BH(n-v*aKv)nQ%+Bo0n=e0qOX&IXy`8@Q+0K9X)$jb%6VvD6>)-G7$-v%Bud;c%rBCgBn<Br;@%*KoPZB&|f_!sQI{8(G@-ugT9d6+Kp}mn#P5&6^iJeD#-$eXF`}+CcMEt)a|AXOy`rkVI$_(X?jgR(k@L_+dd^*_DSN2BQ_yy{pnLXFQKO=mbXMA7p|Gx2G?-~E*Kg7Q#dgSb1QT%4+Ki+?3_+xyIC_XRvV|-4H&-dTuc;A`nM}OZ%@`?RdzUo*1_0jWP_9-43zp6-f$~RGY^@r<2>%rsQWv}KN<Kgkt`)|SiOMk!QgRcj!|2m-jG?H%|&pJE;Jx-PZ^XbCn^Ld!>j87BEhpzaKhN$nt`1|!k#B=?OC)c;qRk6jZG5j3g;m`S{@m2r5eMm3tKEyvadl3Iw@@dHZqYbYZ{{DWhe;=QDYyJ6p*M7eH{N~YmQCjo04v6=rf8zOLR}a{)8|&9gk}oWO$5JmyPb2db>#6LV4_$bvzdG-<pJ_gOyiot7cRl!dp#CENC^Ek>e>2L5m;HwQufuPk4@^JOQ`3JV^XdoCAIyF{e;Anu>L1Jd{;TsA>nTuw*yMw+zemb1-Iu!hq3>_pAG-RD#;c<ISvY(A{N{Li{MnxU`$hYH;O)_QuJeogW1D;vk=K0DeOU8f`Ahnr$p1lJ@<H-X_t`ST`808S?PqQB>xg_;J?lQ8e7|2J|GnwI9<=oXzYic?*!<)EIvR36_w|JO(^u3}&;88(FUdTo`ddWyH{Bol#iz<YrnnC!3HG}K%I_wU-(B_W`zhbo_5Yy#ei?LL@bd@DU+w<']

if __name__ == "__main__":
    main()
