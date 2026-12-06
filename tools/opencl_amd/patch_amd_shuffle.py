import glob, os, io

root = r'I:\AI\work\llama.cpp\ggml\src\ggml-opencl\kernels'
files = sorted(glob.glob(os.path.join(root, '*.cl')))

MARK = 'AMD_GCN_SHUFFLE_FALLBACK'

BLOCK = '''
// {M}: AMD GCN desktop GPUs expose no cl_khr_subgroup_shuffle, so the XOR shuffle
// used by several reduction kernels must be emulated with a broadcast to lane^mask,
// which is exactly equivalent within a subgroup.
#if !defined(cl_intel_required_subgroup_size) && !defined(cl_qcom_reqd_sub_group_size)
#ifndef sub_group_shuffle_xor
#define sub_group_shuffle_xor(val, mask) sub_group_broadcast((val), (get_sub_group_local_id() ^ (mask)))
#endif
#ifndef sub_group_shuffle
#define sub_group_shuffle(val, lane) sub_group_broadcast((val), (lane))
#endif
#endif
'''.replace('{M}', MARK)

count = 0
for path in files:
    with io.open(path, 'r', encoding='utf-8') as f:
        s = f.read()
    if MARK in s:
        continue
    if 'sub_group_shuffle' not in s and 'sub_group_broadcast' not in s:
        # only touch files that actually need it
        continue
    anchor = '#pragma OPENCL EXTENSION cl_khr_fp16 : enable'
    if anchor in s:
        s = s.replace(anchor, anchor + '\n' + BLOCK, 1)
    else:
        s = BLOCK + '\n' + s
    with io.open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(s)
    count += 1

print('patched files:', count)
