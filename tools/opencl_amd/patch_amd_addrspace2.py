import glob, os, io, re

root = r'I:\AI\work\llama.cpp\ggml\src\ggml-opencl\kernels'
files = sorted(glob.glob(os.path.join(root, '*.cl')))

# The AMD clang front end treats void* as generic even when qualified with "global", so any
# pointer comparison against it still trips the disjoint-address-space check. Comparing the
# raw addresses as integers sidesteps the rule entirely and is well defined here because both
# pointers refer into the same global buffer.
p1 = re.compile(r'\b(src1|src2)\s*!=\s*\(global void \*\)src0')
p2 = re.compile(r'\bsrc0\s*!=\s*\(global void \*\)(src1|src2)')
p3 = re.compile(r'\b(src1|src2)\s*!=\s*src0\b')
p4 = re.compile(r'\bsrc0\s*!=\s*(src1|src2)\b')

count = 0
for path in files:
    with io.open(path, 'r', encoding='utf-8') as f:
        s = f.read()
    orig = s
    s = p1.sub(lambda m: '((ulong)%s != (ulong)src0)' % m.group(1), s)
    s = p2.sub(lambda m: '((ulong)src0 != (ulong)%s)' % m.group(1), s)
    s = p3.sub(lambda m: '((ulong)%s != (ulong)src0)' % m.group(1), s)
    s = p4.sub(lambda m: '((ulong)src0 != (ulong)%s)' % m.group(1), s)
    if s != orig:
        with io.open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(s)
        count += 1

print('files changed:', count)
