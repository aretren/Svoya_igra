"""Dependency-free QR Code Model 2, version 3-L, byte encoding for short LAN URLs."""
def _mul(a,b):
    out=0
    while b:
        if b&1: out ^= a
        a <<= 1
        if a&256: a ^= 0x11d
        b >>= 1
    return out

def _ecc(data, n):
    gen=[1]
    root=1
    for _ in range(n):
        tmp=[0]*(len(gen)+1)
        for i,c in enumerate(gen):
            tmp[i]^=c
            tmp[i+1]^=_mul(c,root)
        gen=tmp; root=_mul(root,2)
    result=list(data)+[0]*n
    for i in range(len(data)):
        factor=result[i]
        for j,c in enumerate(gen): result[i+j]^=_mul(c,factor)
    return result[-n:]

def matrix(value):
    raw=value.encode('utf-8')
    if len(raw)>53: raise ValueError('URL too long for QR v3-L')
    bits=[0,1,0,0]
    def append(n,width): bits.extend((n>>i)&1 for i in range(width-1,-1,-1))
    append(len(raw),8)
    for b in raw: append(b,8)
    bits.extend([0]*min(4,440-len(bits)))
    while len(bits)%8: bits.append(0)
    data=[sum(bits[i+j]<<(7-j) for j in range(8)) for i in range(0,len(bits),8)]
    while len(data)<55: data.append(0xec if (len(data)-(len(bits)//8))%2==0 else 0x11)
    bits=[]
    for b in data+_ecc(data,15): append(b,8)
    size=29
    grid=[[None]*size for _ in range(size)]
    def put(x,y,v):
        if 0<=x<size and 0<=y<size: grid[y][x]=bool(v)
    for i in range(size):
        put(6,i,i%2==0); put(i,6,i%2==0)
    for cx,cy in [(3,3),(size-4,3),(3,size-4)]:
        for dy in range(-4,5):
            for dx in range(-4,5):
                put(cx+dx,cy+dy,max(abs(dx),abs(dy)) not in (2,4))
    for dy in range(-2,3):
        for dx in range(-2,3):
            put(22+dx,22+dy,max(abs(dx),abs(dy))!=1)
    # Format L, mask 0 with BCH check and format XOR mask.
    fmt=0x77c4
    bit=lambda i: (fmt>>i)&1
    for i in range(6): put(8,i,bit(i))
    put(8,7,bit(6)); put(8,8,bit(7)); put(7,8,bit(8))
    for i in range(9,15): put(14-i,8,bit(i))
    for i in range(8): put(size-1-i,8,bit(i))
    for i in range(8,15): put(8,size-15+i,bit(i))
    put(8,size-8,True)
    index=0
    right=size-1
    up=True
    while right>=1:
        if right==6: right=5
        for y in (range(size-1,-1,-1) if up else range(size)):
            for x in (right,right-1):
                if grid[y][x] is None:
                    v=bits[index] if index<len(bits) else 0
                    grid[y][x]=bool(v)^((x+y)%2==0)
                    index+=1
        up=not up; right-=2
    return grid

def svg(value):
    grid=matrix(value)
    path=''.join(f'M{x+4},{y+4}h1v1h-1z' for y,row in enumerate(grid) for x,v in enumerate(row) if v)
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 37 37" shape-rendering="crispEdges"><rect width="37" height="37" fill="white"/><path d="{path}" fill="#10171c"/></svg>'
