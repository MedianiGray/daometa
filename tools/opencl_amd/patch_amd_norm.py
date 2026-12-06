import io,re,glob,os
d=r"I:\AI\work\llama.cpp\ggml\src\ggml-opencl"
files=glob.glob(os.path.join(d,"ops","*.cpp"))+glob.glob(os.path.join(d,"*.cpp"))
total=0
for f in files:
    s=open(f,encoding="utf-8",errors="surrogateescape").read()
    if "Unsupported GPU" not in s: continue
    lines=s.split("\n")
    out=[];pend=False;changed=0
    for i,ln in enumerate(lines):
        out.append(ln)
        if "Unsupported GPU" in ln:
            # 回溯最近的 ADRENO 判断行
            for j in range(len(out)-1,-1,-1):
                t=out[j]
                if "gpu_family == ADRENO" in t and "AMD_GCN" not in t:
                    out[j]=t.replace("gpu_family == ADRENO","(gpu_family == ADRENO || gpu_family == AMD_GCN)")
                    changed+=1
                    break
    if changed:
        open(f,"w",encoding="utf-8",newline="").write("\n".join(out))
        print(os.path.basename(f),changed); total+=changed
print("TOTAL",total)
