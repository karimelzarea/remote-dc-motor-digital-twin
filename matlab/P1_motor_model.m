J=0.01; 
B=0.1;
K=0.01;
R=1;
L=0.5;

A=[0 1 0; 0 -B/J K/J; 0 -K/L -R/L];
B=[0; 0; 1/L];
C_speed=[0 1 0];
C_position=[1 0 0];
D=0;

sys_speed = ss(A,B,C_speed,D);
G_speed = tf(sys_speed)
pole(G_speed)
dcgain(G_speed)

figure;
step(G_speed, 3);
grid on
title('Open loop speed response to 1 V step')
stepinfo(G_speed)

sys_pos= ss(A,B,C_position,D);
G_pos=tf(sys_pos)
pole(G_pos)
dcgain(G_pos)

figure;
step(G_pos, 3);
grid on
title('Open loop position response to 1 V step')
% stepinfo is not meaningful here: position has a pole at s = 0
% (integrator), so under a constant 1 V it ramps forever and has no
% final value -> MATLAB warns and returns NaN.

%% Save reference data for the Python validation
% Save into the repo's docs\matlab folder so validate_model.py can find it
cd(fileparts(mfilename('fullpath')))   % go to the folder this script is saved in
[y, t] = step(G_speed, 0:0.001:3);        % speed response to a 1 V step, every 1 ms for 3 s
writematrix([t y], 'matlab_ref_speed_step.csv');   % column 1 = time, column 2 = speed
disp('CSV saved')