import glob, os, io, re

root = r'I:\AI\work\llama.cpp\ggml\src\ggml-opencl\kernels'
files = sorted(glob.glob(os.path.join(root, '*.cl')))

# OpenCL C 2.0 rejects comparisons between a global void* and a typed global pointer
# ("Operands are in disjoint address spaces"). Cast the void* to global void* explicitly,
# which is a no-op semantically but satisfies the address-space rules.
pat = re.compile(r'\b(src1|src2)\s*!=\s*src0\b')
pat2 = re.compile(r'\bsrc0\s*!=\s*(src1|src2)\b')

count = 0
for path in files:
    with io.open(path, 'r', encoding='utf-8') as f:
        s = f.read()
    orig = s
    s = pat.sub(lambda m: '%s != (global void *)src0' % m.group(1), s)
    s = pat2.sub(lambda m: 'src0 != (global void *)%s' % m.group(1), s)
    if s != orig:
        with io.open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(s)
        count += 1

print('files changed:', count)
