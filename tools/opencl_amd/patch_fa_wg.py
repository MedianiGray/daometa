p=r"I:\AI\work\llama.cpp\ggml\src\ggml-opencl\ops\flash_attn.cpp"
s=open(p,encoding="utf-8",errors="surrogateescape").read()
old="            const size_t lt_wg = 128;"
new="            const size_t lt_wg = (backend_ctx->gpu_family == GPU_FAMILY::AMD_GCN) ? 64 : 128;"
assert s.count(old)==1, s.count(old)
s=s.replace(old,new,1)
open(p,"w",encoding="utf-8",newline="").write(s)
print("ok")
