import glob,os,re
root=r"I:\AI\work\llama.cpp\ggml\src\ggml-opencl"
files=glob.glob(os.path.join(root,"ops","*.cpp"))+glob.glob(os.path.join(root,"*.cpp"))
patA=re.compile(r'backend_ctx->gpu_family == ADRENO(?!\s*\|\|)')
patB=re.compile(r'backend_ctx->gpu_family == GPU_FAMILY::ADRENO(?!\s*\|\|)')
skip={"mul_mat.cpp":{638,3469}}
tot=0
for f in files:
    name=os.path.basename(f)
    lines=open(f,encoding="utf-8",errors="surrogateescape").read().split("\n")
    ch=0
    for i,ln in enumerate(lines,1):
        if name in skip and i in skip[name]: continue
        if "AMD_GCN" in ln: continue
        new=patA.sub("(backend_ctx->gpu_family == ADRENO || backend_ctx->gpu_family == AMD_GCN)",ln)
        new=patB.sub("(backend_ctx->gpu_family == GPU_FAMILY::ADRENO || backend_ctx->gpu_family == GPU_FAMILY::AMD_GCN)",new)
        if new!=ln: lines[i-1]=new; ch+=1
    if ch:
        open(f,"w",encoding="utf-8",newline="").write("\n".join(lines))
        print(name,ch); tot+=ch
print("TOTAL",tot)
