"""Build the DecryptFresh hook bytes exactly as PlainPac does and disassemble them."""
from capstone import Cs, CS_ARCH_X86, CS_MODE_64
import struct

BLOCK = 0x10000000
BANK_LEN = 32951200
BANK_POS = 3033315904
BODY = 0x7FF800001000

code = bytearray()


def b(*x):
    code.extend(x)


def movrax(v):
    b(0x48, 0xB8)
    code.extend(struct.pack('<Q', v))


def mov10(v):
    b(0x49, 0xBA)
    code.extend(struct.pack('<Q', v))


def inc(off):
    mov10(BLOCK + off)
    b(0x49, 0xFF, 0x02)


def store_rdx(off):
    mov10(BLOCK + off)
    b(0x49, 0x89, 0x12)


def store_r8(off):
    mov10(BLOCK + off)
    b(0x4D, 0x89, 0x02)


inc(1040)
store_rdx(2120)
store_r8(2128)

mov10(BLOCK + 2168); b(0x49, 0x83, 0x3A, 0x00)
b(0x0F, 0x84); je_no_arm = len(code); code.extend(b'\0\0\0\0')
inc(2176)
b(0xE9); jmp_arm = len(code); code.extend(b'\0\0\0\0')
no_arm = len(code)

b(0x81, 0xFA); code.extend(struct.pack('<I', BANK_POS & 0xffffffff))
b(0x0F, 0x84); je_pos = len(code); code.extend(b'\0\0\0\0')

b(0x89, 0xD0)
b(0x2D); code.extend(struct.pack('<I', BANK_POS & 0xffffffff))
b(0x3D); code.extend(struct.pack('<i', BANK_LEN))
b(0x0F, 0x83); jae_len = len(code); code.extend(b'\0\0\0\0')
inc(2136)
b(0x49, 0x89, 0xD3)
mov10(BANK_POS)
b(0x4D, 0x29, 0xD3)
b(0xE9); jmp_ret = len(code); code.extend(b'\0\0\0\0')

length_at = len(code)
b(0x41, 0x81, 0xF8); code.extend(struct.pack('<i', BANK_LEN - 16))
b(0x0F, 0x82); jb_normal = len(code); code.extend(b'\0\0\0\0')
b(0x41, 0x81, 0xF8); code.extend(struct.pack('<i', BANK_LEN + 16))
b(0x0F, 0x87); ja_normal = len(code); code.extend(b'\0\0\0\0')
b(0x45, 0x31, 0xDB)

ret_at = len(code)
inc(2112)
mov10(BLOCK + 2144); b(0x49, 0xC7, 0x02, 1, 0, 0, 0)
store_rdx(2152)
store_r8(2160)
mov10(BLOCK + 2168); b(0x49, 0xC7, 0x02, 0, 0, 0, 0)
b(0x41, 0xBA); code.extend(struct.pack('<i', BANK_LEN))
b(0x45, 0x29, 0xDA)
b(0x45, 0x85, 0xC0)
b(0x74, 0x07)
b(0x45, 0x39, 0xD0)
b(0x45, 0x0F, 0x42, 0xD0)
b(0x4D, 0x85, 0xC9)
b(0x74, 0x03)
b(0x45, 0x89, 0x11)
mov10(BLOCK + 2104)
b(0x49, 0x8B, 0x02)
b(0x4C, 0x01, 0xD8)
b(0xC3)

pos_at = len(code)
b(0x45, 0x31, 0xDB)
b(0xE9); jmp_ret2 = len(code); code.extend(b'\0\0\0\0')

normal = len(code)
# stand-in for the saved prologue and jmp target
code.extend(b'\x90' * 21)
mov10(BODY)
b(0x41, 0xFF, 0xE2)


def set_jump(at, dest):
    struct.pack_into('<i', code, at, dest - (at + 4))


set_jump(jb_normal, normal)
set_jump(ja_normal, normal)
set_jump(jmp_ret, ret_at)
set_jump(jmp_ret2, ret_at)
set_jump(jmp_arm, pos_at)
set_jump(jae_len, length_at)
set_jump(je_no_arm, no_arm)
struct.pack_into('<i', code, je_pos, pos_at - (je_pos + 4))
while len(code) < 512:
    code.append(0x90)

md = Cs(CS_ARCH_X86, CS_MODE_64)
md.detail = True
starts = {}
for ins in md.disasm(bytes(code), BLOCK):
    starts[ins.address] = ins

for ins in md.disasm(bytes(code), BLOCK):
    target = ''
    if ins.mnemonic.startswith('j'):
        try:
            target = ' -> %x' % ins.operands[0].imm
        except Exception:
            pass
    print('%08x  %-24s %s%s' % (ins.address, ins.bytes.hex(' '), ins.mnemonic + ' ' + ins.op_str, target))

print('sizes: length_at', length_at, 'ret_at', ret_at, 'pos_at', pos_at, 'normal', normal, 'total', len(code))
print('no_arm', no_arm)
labels = ['je_pos', 'jae_len', 'jmp_ret', 'jb_normal', 'ja_normal', 'jmp_ret2', 'je_no_arm', 'jmp_arm']
at_list = [je_pos, jae_len, jmp_ret, jb_normal, ja_normal, jmp_ret2, je_no_arm, jmp_arm]
for name, at in zip(labels, at_list):
    print(name, 'disp at', at, 'value', struct.unpack_from('<i', code, at)[0])
targets = [struct.unpack_from('<i', code, at)[0] + (at + 4) for at in at_list]
print('all targets on instruction starts:', all((BLOCK + t) in starts for t in targets), [hex(BLOCK + t) for t in targets])
