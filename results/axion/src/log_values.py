"""A few thousand libm values only, no local search."""
import sys,math,platform
print('#',platform.system(),platform.machine(),platform.release(),platform.python_version())
for line in sys.stdin:
    collection,f=line.split()
    n={'wiki':1000000,'scidocs':25657}[collection]
    print(collection,f,math.log((n+1.0)/(int(f)+.5)).hex())
