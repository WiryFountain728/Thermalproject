import os, sys, random, time

# --- CONFIGURATION ---
ITERATIONS = 50 
HOME = os.path.expanduser("~")
GEM5_DIR = os.path.join(HOME, "gem5")
HOTSPOT_DIR = os.path.join(HOME, "HotSpot")
OUTPUT_CSV = "final_dataset.csv"

# --- PART 1: THE GOLDEN RATIO WORKLOADS ---
benchmarks = {
    # 1. COMPUTE: N=85 
    # Size: ~86KB (Breaks 64KB L1 Cache -> Forces Misses)
    # Ops: ~1.2 Million (Takes ~2-3 seconds to simulate)
    "MatrixMul": """
        #include <stdio.h>
        #define N 85
        int main() {
            int i,j,k; 
            volatile int res = 0;
            int A[N][N], B[N][N], C[N][N];
            
            for(i=0;i<N;i++) for(j=0;j<N;j++) { A[i][j]=i; B[i][j]=j; C[i][j]=0; }
            
            for(i=0;i<N;i++) 
                for(j=0;j<N;j++) 
                    for(k=0;k<N;k++) 
                        C[i][j] += A[i][k] * B[k][j];
            return 0;
        }
    """,
    # 2. MEMORY: 10,000 HOPS
    # Fast enough to finish, Random enough to miss Cache.
    "MemWalk": """
        #include <stdio.h>
        #include <stdlib.h>
        #define SIZE 8*1024*1024 
        int main() {
            int *arr = (int*)malloc(SIZE * sizeof(int));
            int i, idx = 0;
            volatile int sink = 0;
            
            for(i=0; i<SIZE; i++) arr[i] = (i * 12345 + 6789) % SIZE;
            
            // 10,000 hops (The Sweet Spot)
            for(i=0; i<10000; i++) { 
                idx = arr[idx]; 
                sink = idx; 
            }
            return 0;
        }
    """,
    # 3. MIXED: Balanced
    "Mixed": """
        #include <stdio.h>
        #include <stdlib.h>
        #define N 50
        #define SIZE 4*1024*1024
        int main() {
            int i,j;
            int A[N][N];
            int *arr = (int*)malloc(SIZE * sizeof(int));
            int idx = 0;
            volatile int sink = 0;

            for(i=0; i<SIZE; i++) arr[i] = (i * 54321) % SIZE;

            for(i=0;i<N;i++) for(j=0;j<N;j++) A[i][j] = i*j;

            for(i=0; i<5000; i++) { 
                idx = arr[idx];
                sink = idx;
            }
            return 0;
        }
    """
}

# --- HELPER FUNCTIONS ---
def run(cmd):
    if os.system(cmd) != 0:
        print(f"!!! ERROR executing: {cmd}")

def get_gem5_stats(stat_file):
    stats = {'ipc': 0.1, 'l2_misses': 0, 'sim_seconds': 0.001}
    if not os.path.exists(stat_file): return stats
    
    with open(stat_file) as f:
        for line in f:
            if "system.cpu.ipc" in line:
                stats['ipc'] = float(line.split()[1])
            
            if "l2" in line and "miss" in line and "total" in line:
                 try: stats['l2_misses'] = int(float(line.split()[1]))
                 except: pass

            if "simSeconds" in line or "sim_seconds" in line:
                stats['sim_seconds'] = float(line.split()[1])
                
    return stats

def get_all_temps(file):
    temps = {'Core0': 0.0, 'Core1': 0.0, 'Core2': 0.0, 'Core3': 0.0}
    if not os.path.exists(file): return temps
    with open(file) as f:
        for line in f:
            parts = line.split()
            if len(parts) >= 2 and parts[0] in temps:
                temps[parts[0]] = round(float(parts[1]) - 273.15, 2)
    return temps

# --- SETUP ---
print(">>> [INIT] Setting up...")
if not os.path.exists(HOTSPOT_DIR):
    sys.exit(1)

with open(OUTPUT_CSV, "w") as f:
    f.write("Benchmark,Target_Core,IPC,L2_Misses,Exe_Time,Active_Power,Background_Power,Temp_Core0,Temp_Core1,Temp_Core2,Temp_Core3\n")

# --- GENERATION LOOP ---
print(f">>> [START] Generating {ITERATIONS} datapoints (Calculated Mode)...")

for i in range(1, ITERATIONS + 1):
    bench_name = random.choice(list(benchmarks.keys()))
    target_core = f"Core{random.randint(0,3)}"
    
    with open("benchmark.c", "w") as f: f.write(benchmarks[bench_name])
    run("gcc -static -O0 benchmark.c -o benchmark")

    print(f"    ...Running Gem5 for {bench_name}...", end="\r")
    cmd = (f"{GEM5_DIR}/build/X86/gem5.opt --outdir=m5out "
           f"{GEM5_DIR}/configs/deprecated/example/se.py --cmd=benchmark "
           f"--cpu-type=DerivO3CPU --caches --l2cache > /dev/null 2>&1")
    os.system(cmd)

    stats = get_gem5_stats("m5out/stats.txt")
    
    # Power Model
    power_scale = 8.0 
    if stats['ipc'] < 1.0: power_scale = 4.0
    active_power = round(4.0 + (stats['ipc'] * power_scale), 4)
    bg_power = round(random.uniform(0.5, 4.5), 4)

    with open("power.trace", "w") as f:
        f.write("Core0\tCore1\tCore2\tCore3\n")
        vals = []
        for c in ["Core0", "Core1", "Core2", "Core3"]:
            if c == target_core: vals.append(str(active_power))
            else: vals.append(str(bg_power))
        f.write("\t".join(vals) + "\n")

    cmd = (f"{HOTSPOT_DIR}/hotspot -c {HOTSPOT_DIR}/hotspot.config "
           f"-f {HOTSPOT_DIR}/quad.flp -p power.trace -steady_file temp.out > /dev/null 2>&1")
    os.system(cmd)

    temps = get_all_temps("temp.out")
    
    row = (f"{bench_name},{target_core},{stats['ipc']:.4f},{stats['l2_misses']},{stats['sim_seconds']:.6f},"
           f"{active_power},{bg_power},"
           f"{temps['Core0']},{temps['Core1']},{temps['Core2']},{temps['Core3']}")
           
    with open(OUTPUT_CSV, "a") as f:
        f.write(row + "\n")
        
    print(f"[{i}/{ITERATIONS}] {bench_name} | Misses: {stats['l2_misses']} | Time: {stats['sim_seconds']:.4f}s | TgtTemp: {temps[target_core]}C")
