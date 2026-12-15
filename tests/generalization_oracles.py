"""Test-only independent reference implementations.

None is a V37 primitive. The solver never imports this module, and receives
only sample pairs. These are authored synthetic open benchmarks, not secret
third-party tests or physical recordings.
"""
import math

TASKS=('asymmetric_arctangent','dual_history_soft_knee','fractional_echo')
def fixture(task,rate,phase,period,amplitude):
    n=6000;x=[];y=[];fast=slow=0.
    a=math.exp(-1/(rate*.0073));b=math.exp(-1/(rate*.052))
    lag=rate*.00735;integer=int(lag);fraction=lag-integer
    for i in range(n):
        level=amplitude*(.18 if (i//period)%3==0 else .65 if (i//period)%3==1 else 1.)
        v=level*(.77*math.sin(2*math.pi*197*i/rate+phase)+.23*math.sin(2*math.pi*463*i/rate+.4*phase))
        x.append(v)
        if task=='asymmetric_arctangent':
            target=math.atan(2.37*(v+.19*v*v))/math.atan(2.37)
        elif task=='dual_history_soft_knee':
            fast=a*fast+(1-a)*abs(v);slow=b*slow+(1-b)*v*v
            envelope=.65*fast+.35*math.sqrt(slow)
            u=v/(1+1.7*envelope**1.35)
            target=math.atan(2.15*u)/math.atan(2.15)
        elif task=='fractional_echo':
            j=i-integer
            delayed=(1-fraction)*x[j] if j>=0 else 0.
            if j>=1:delayed+=fraction*x[j-1]
            target=.62*v+.38*delayed
        else:raise ValueError('Unknown benchmark task')
        y.append(target)
    return rate,x,y
