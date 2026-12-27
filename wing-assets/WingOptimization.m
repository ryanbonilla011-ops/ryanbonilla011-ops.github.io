% Aircraft Wing Optimization - comparative aerodynamic analysis
% Analytical screening model; does not contain original CFD measurements.
% NACA TR-824: pp. 5, 13, 71, 90; NASA Glenn induced drag relation.
% Run WingOptimization in MATLAB R2019b or later. No toolboxes needed.
clear; clc; close all
names = ["NACA 0012","NACA 2412","NACA 4412"];
m = [0 .02 .04]; p = .4; t = .12; scale = m/.06;
cli = .76*scale; ai = .74*scale; cm = -.157*scale;
a0 = 2*pi;
alpha0 = ai-rad2deg(cli/a0);
alpha = (-4:.05:8)';
cl = a0*deg2rad(alpha-alpha0);
x = (1-cos(linspace(0,pi,401)'))/2;
yt = 5*t*(.2969*sqrt(x)-.1260*x-.3516*x.^2+...
    .2843*x.^3-.1015*x.^4);
figure('Name','Airfoil Geometry'); hold on; axis equal; grid on
for j=1:3
    yc=zeros(size(x)); dz=yc; q=x<=p;
    yc(q)=m(j)/p^2*(2*p*x(q)-x(q).^2);
    yc(~q)=m(j)/(1-p)^2*(1-2*p+2*p*x(~q)-x(~q).^2);
    dz(q)=2*m(j)/p^2*(p-x(q));
    dz(~q)=2*m(j)/(1-p)^2*(p-x(~q));
    theta=atan(dz);
    xu=x-yt.*sin(theta); yu=yc+yt.*cos(theta);
    xl=x+yt.*sin(theta); yl=yc-yt.*cos(theta);
    plot([flipud(xu);xl],[flipud(yu);yl],'LineWidth',1.5);
end
xlabel('x/c'); ylabel('y/c'); legend(names,'Location','best')
figure('Name','Section lift'); plot(alpha,cl,'LineWidth',1.5)
grid on; xlabel('Angle of attack (deg)'); ylabel('c_l')
legend(names,'Location','best')
% Published NACA TR-824 velocity data at common interior stations.
xp=[.0125 .025 .05 .075 .10 .15 .20 .25 .30 .40 .50 .60 .70 .80 .90 .95]';
v0=[1.005 1.114 1.174 1.184 1.188 1.188 1.183 1.174 ...
    1.162 1.135 1.108 1.080 1.053 1.022 .978 .952]';
dva=[1.199 .934 .685 .558 .479 .381 .319 .273 ...
    .239 .187 .149 .118 .092 .068 .044 .029]';
dv64=[.064 .098 .137 .167 .187 .218 .242 .258 ...
    .260 .250 .228 .207 .188 .159 .117 .084]';
clTarget=.5;
inc=dv64*scale+dva*(clTarget-cli);
vu=v0+inc; vl=v0-inc;
cpu=1-vu.^2; cpl=1-vl.^2;
figure('Name','Section pressure at cl=0.5')
tiledlayout(1,3,'TileSpacing','compact')
for j=1:3
    nexttile; plot(xp,cpu(:,j),'-o',xp,cpl(:,j),'--s')
    set(gca,'YDir','reverse'); grid on; ylim([-1.6 .8])
    xlabel('x/c'); ylabel('C_p'); title(names(j))
    legend('Upper','Lower','Location','best')
end
[~,i30]=min(abs(xp-.3));
fprintf('NACA 2412 benchmark at x/c=0.30: Cp_u %.4f, Cp_l %.4f\n',...
    cpu(i30,2),cpl(i30,2))
% Screening assumptions ONLY - not measured polars.
AR=8; e=.8; cdref=.0065; Rref=3e6; kp=.008; R=[.5e6 1e6 3e6];
k=1/(pi*e*AR); a=a0/(1+a0*k);
CL=(0:.002:1.2)'; CLtarget=.5;
wingAlpha=alpha0+rad2deg(CLtarget/a);
CDprofile=cdref+kp*(CLtarget-cli).^2;
CDinduced=k*CLtarget^2; CD=CDprofile+CDinduced;
LD=CLtarget./CD;
feasible=wingAlpha<=4.5 & abs(cm)<=.08;
T=table(names',alpha0',cli',cm',wingAlpha',CDprofile',...
    repmat(CDinduced,3,1),CD',LD',feasible',...
    'VariableNames',{'Airfoil','alpha0_deg','cl_design','cm_c4',...
    'alpha_wing_deg','CD_profile','CD_induced','CD','LD','Feasible'});
disp(T); writetable(T,'Wing Target Lift Results.csv');
figure('Name','Wing drag and efficiency')
tiledlayout(1,2,'TileSpacing','compact')
nexttile; hold on; grid on
cd=cdref+kp*(CL-cli).^2+k*CL.^2;
plot(CL,cd,'LineWidth',1.5)
xlabel('C_L'); ylabel('C_D'); legend(names,'Location','best')
nexttile; hold on; grid on
plot(CL,CL./cd,'LineWidth',1.5); xlabel('C_L'); ylabel('L/D')
legend(names,'Location','best')
% Analytical optimum of quadratic screening polar, within CL range.
cd0=cdref*(Rref./R').^.2;
CLopt=sqrt((cd0+kp*cli.^2)/(kp+k));
CDopt=cd0+kp*(CLopt-cli).^2+k*CLopt.^2;
LDopt=CLopt./CDopt;
alphaOpt=alpha0+rad2deg(CLopt/a);
for i=1:numel(R)
    for j=1:3
        fprintf('Re=%g %s: CL*=%.4f alpha*=%.3f L/D*=%.3f\n',...
            R(i),char(names(j)),CLopt(i,j),alphaOpt(i,j),LDopt(i,j));
    end
end
writematrix([R' LDopt],'Wing Reynolds Sensitivity.csv')
