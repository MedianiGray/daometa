import glob, os, io

root = r'I:\AI\work\llama.cpp\ggml\src\ggml-opencl\kernels'
files = sorted(glob.glob(os.path.join(root, '*.cl')))

patched = []
skipped = []

for path in files:
    with io.open(path, 'r', encoding='utf-8') as f:
        lines = f.read().split('\n')

    changed = False
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s in ('#ifdef INTEL_GPU', '#if defined(INTEL_GPU)', '#ifdef  INTEL_GPU'):
            depth = 1
            j = i + 1
            adr_start = None
            adr_end = None
            while j < len(lines):
                t = lines[j].strip()
                if t.startswith('#if'):
                    depth += 1
                elif t == '#endif':
                    depth -= 1
                    if depth == 0:
                        break
                elif depth == 1 and t.startswith('#elif') and 'ADRENO_GPU' in t:
                    adr_start = j + 1
                elif depth == 1 and t.startswith('#else') and adr_start is not None and adr_end is None:
                    adr_end = j
                j += 1
            if adr_start is not None and j < len(lines):
                if adr_end is None:
                    adr_end = j
                body = lines[adr_start:adr_end]
                # already patched?
                already = any('AMD_GCN' in x for x in lines[max(0, i-1):i+1])
                if not already and body:
                    ins = ['', '#else', '// AMD GCN desktop GPUs (wavefront 64) reuse the Adreno geometry.',
                           '// Enabled via GGML_OPENCL_AMD_GCN in cl-common.cpp.'] + body
                    lines = lines[:j] + ins + lines[j:]
                    changed = True
                    i = j + len(ins)
                    continue
        i += 1

    if changed:
        with io.open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(lines))
        patched.append(os.path.basename(path))
    else:
        skipped.append(os.path.basename(path))

print('patched:', len(patched))
print('total:', len(files))
print('no-intel-branch:', len(skipped))
for x in patched[:50]:
    print('  +', x)
