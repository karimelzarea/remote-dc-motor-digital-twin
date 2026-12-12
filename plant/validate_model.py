from pathlib import Path
import numpy as np
import matplotlib.pyplot as plt
from motor_model import MotorModel

# Find the MATLAB reference file: repo/docs/matlab/matlab_ref_speed_step.csv
repo = Path(__file__).parent.parent
found = list(repo.rglob('matlab_ref_speed_step.csv'))   # search every folder in the repo
if not found:
    raise FileNotFoundError('matlab_ref_speed_step.csv not found anywhere in the repo - run the MATLAB script first')
csv_path = found[0]
print('Using MATLAB reference:', csv_path)

ref = np.loadtxt(csv_path, delimiter=',')
t_ref, w_ref = ref[:, 0], ref[:, 1]      # column 1 = time, column 2 = speed

h = 0.001                                 # 1 ms step, same as the MATLAB time vector
for method in ['euler', 'rk4']:
    m = MotorModel()
    w = [0.0]
    for _ in range(len(t_ref) - 1):
        getattr(m, 'step_' + method)(1.0, h)    # 1 V step input, like MATLAB step()
        w.append(m.omega)
    w = np.array(w)

    err = np.max(np.abs(w - w_ref)) / w_ref[-1] * 100
    print(f'{method}: max error = {err:.2e} % of final speed  ->  '
          f'{"PASS" if err < 1 else "FAIL"} (target < 1 %)')
    plt.plot(t_ref, w, label=f'Python {method}')

plt.plot(t_ref, w_ref, 'k--', label='MATLAB reference')
plt.xlabel('t [s]')
plt.ylabel(r'$\omega$ [rad/s]')
plt.title('Python motor model vs MATLAB reference (1 V step)')
plt.grid(True)
plt.legend()
plt.savefig(Path(__file__).parent / 'validation.png', dpi=150)
plt.show()