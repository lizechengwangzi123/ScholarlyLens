import os
import subprocess
import sys

def run_command(cmd):
    print(f"Executing: {cmd}")
    process = subprocess.Popen(cmd, shell=True)
    process.wait()

if __name__ == "__main__":
    print("=== Scholarly Lens App Packager (Optimized) ===")
    
    # 1. Install requirements and missing platformdirs
    run_command(f"{sys.executable} -m pip install -r requirements.txt platformdirs")
    
    # 2. Ensure data is processed
    if not os.path.exists('app/data/journal_db.json'):
        print("Processing journal database...")
        run_command(f"{sys.executable} app/scripts/process_data.py")
    
    # 3. Build with PyInstaller
    # Using --exclude-module to avoid issues with heavy/unnecessary libraries in Anaconda
    sep = ';' if os.name == 'nt' else ':'
    
    # Exclude list to make the app smaller and avoid hook errors
    excludes = [
        "notebook", "IPython", "jupyter", "matplotlib", "numpy", "pandas", 
        "pygame", "PIL", "tkinter", "scipy"
    ]
    exclude_args = " ".join([f"--exclude-module {mod}" for mod in excludes])
    
    # On Mac, --onefile and --noconsole can conflict if creating a .app bundle.
    # We'll use --onefile but keep it as a standalone executable for simplicity first.
    build_cmd = (
        f"pyinstaller --noconsole --onefile "
        f"{exclude_args} "
        f"--add-data \"app/templates{sep}app/templates\" "
        f"--add-data \"app/data{sep}app/data\" "
        f"--name \"ScholarlyLens\" "
        f"app/main.py"
    )
    
    run_command(build_cmd)
    
    print("\n=== Done! ===")
    print(f"Your App is ready in the 'dist' folder.")
