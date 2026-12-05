# Снимает с libneurosdk2.so требования версий glibc новее, чем в Ubuntu 22.04 (GLIBC_2.36, GLIBC_2.38):
#  - в .gnu.version_r помечает эти версии как weak (загрузчик не падает с "version not found");
#  - в .gnu.version у символов этих версий ставит индекс 1 (без версии) — они ищутся по имени
#    и находятся в libneurosdk_compat.so (или в libc/libm 22.04, как fmod).
# Запуск: python3 patch_neurosdk.py neurosdk_linux/libneurosdk2.so
import struct
import sys

VERSIONS = {b"GLIBC_2.36", b"GLIBC_2.38"}
VER_FLG_WEAK = 0x2
SHT_DYNSYM, SHT_GNU_VERNEED, SHT_GNU_VERSYM = 11, 0x6FFFFFFE, 0x6FFFFFFF

path = sys.argv[1]
data = bytearray(open(path, "rb").read())
assert data[:4] == b"\x7fELF" and data[4] == 2 and data[5] == 1, "нужен ELF64 little-endian"

e_shoff, = struct.unpack_from("<Q", data, 0x28)
e_shentsize, e_shnum = struct.unpack_from("<HH", data, 0x3A)
sections = []
for i in range(e_shnum):
    sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size, sh_link, sh_info, sh_addralign, sh_entsize = \
        struct.unpack_from("<IIQQQQIIQQ", data, e_shoff + i * e_shentsize)
    sections.append(dict(type=sh_type, offset=sh_offset, size=sh_size, link=sh_link, entsize=sh_entsize))

dynsym = next(s for s in sections if s["type"] == SHT_DYNSYM)
dynstr = sections[dynsym["link"]]
verneed = next(s for s in sections if s["type"] == SHT_GNU_VERNEED)
versym = next(s for s in sections if s["type"] == SHT_GNU_VERSYM)


def cstr(off):
    start = dynstr["offset"] + off
    return bytes(data[start:data.index(0, start)])


# 1) Verneed/Vernaux: помечаем нужные версии weak, запоминаем их индексы
indices = {}
off = verneed["offset"]
while True:
    vn_version, vn_cnt, vn_file, vn_aux, vn_next = struct.unpack_from("<HHIII", data, off)
    aux = off + vn_aux
    for _ in range(vn_cnt):
        vna_hash, vna_flags, vna_other, vna_name, vna_next = struct.unpack_from("<IHHII", data, aux)
        name = cstr(vna_name)
        if name in VERSIONS:
            struct.pack_into("<H", data, aux + 4, vna_flags | VER_FLG_WEAK)
            indices[vna_other & 0x7FFF] = name.decode()
        aux += vna_next
    if not vn_next:
        break
    off += vn_next

# 2) Versym: символам этих версий — индекс 1 (глобальный, без версии)
patched = []
count = dynsym["size"] // dynsym["entsize"]
for i in range(count):
    vs_off = versym["offset"] + 2 * i
    ndx, = struct.unpack_from("<H", data, vs_off)
    if (ndx & 0x7FFF) in indices:
        st_name, = struct.unpack_from("<I", data, dynsym["offset"] + i * dynsym["entsize"])
        patched.append(f"{cstr(st_name).decode()}@{indices[ndx & 0x7FFF]}")
        struct.pack_into("<H", data, vs_off, 1)

open(path, "wb").write(data)
print("weak:", ", ".join(sorted(set(indices.values()))) or "нет")
print("без версии:", ", ".join(patched) or "нет")
