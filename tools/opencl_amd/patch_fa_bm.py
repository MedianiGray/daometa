p=r"I:\AI\work\llama.cpp\ggml\src\ggml-opencl\fa_tune.h"
s=open(p,encoding="utf-8",errors="surrogateescape").read()
old="    {112, 112, 64, 32, 2, 64}, {128, 128, 64, 32, 2, 64},"
new="    {112, 112, 64, 32, 2, 64}, {128, 128, 32, 32, 1, 0},   // AMD GCN desktop: WG 128 exhausts LDS on GCN 1.0; 32-thread tile verified OK"
assert old in s
s=s.replace(old,new,1)
open(p,"w",encoding="utf-8",newline="").write(s)
print("ok")
