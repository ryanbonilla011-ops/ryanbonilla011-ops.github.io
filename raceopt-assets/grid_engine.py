"""RaceOpt full-field event-driven reference engine. Seconds, kg, laps.
All demonstration values are synthetic; rules implement a documented subset.
"""
from __future__ import annotations
import argparse, copy, csv, heapq, itertools, json, math, random, statistics, time
from collections import Counter
from pathlib import Path
from raceopt import percentile

ROOT=Path(__file__).resolve().parents[1]
SYNTHETIC=ROOT/'data'/'grid_config.json'
DEFAULT=ROOT/'data'/'abu_dhabi_2021.json'
DRY=('S','M','H')
CONTROLS=('GREEN','VSC','SC')
WEATHER=('DRY','DAMP','WET')

def finite(v): return type(v) in (int,float) and math.isfinite(v)
def load_grid(path=DEFAULT):
    with open(path,encoding='utf-8') as f: c=json.load(f)
    validate_grid(c); return c

def validate_grid(c):
    ints={'laps':(10,100),'min_stint':(1,30),'grid_step':(1,10),'sc_min_laps':(1,20),'sc_max_laps':(1,20),
          'vsc_min_laps':(1,20),'vsc_max_laps':(1,20),'rain_start':(1,100),'rain_end':(1,100),
          'rain_jitter':(0,20),'adaptive_window':(0,10),'max_adaptive_stops':(1,12),'weather_min_remaining':(1,15)}
    for k,(lo,hi) in ints.items():
        if type(c[k]) is not int or not lo<=c[k]<=hi: raise ValueError(f'Invalid {k}: expected integer {lo}–{hi}')
    for k in ('sc_probability','vsc_probability','rain_probability','heavy_rain_probability','red_probability','retirement_probability','sc_catchup_fraction'):
        if not finite(c[k]) or not 0<=c[k]<=1: raise ValueError(f'Invalid {k}')
    if c['sc_probability']+c['vsc_probability']>1: raise ValueError('SC + VSC start hazards exceed 1')
    if not (c['sc_min_laps']<=c['sc_max_laps'] and c['vsc_min_laps']<=c['vsc_max_laps']): raise ValueError('Invalid caution duration')
    if c['rain_probability'] and not 1<=c['rain_start']<=c['rain_end']<=c['laps']: raise ValueError('Invalid rainfall window')
    for k in ('base_pace','track_length_km','fuel_start','fuel_burn','fuel_coefficient','pit_loss','sc_pit_loss','vsc_pit_loss','sc_lap_extra','vsc_lap_extra','pace_sigma','degradation_sigma','pit_sigma','traffic_window','traffic_max_delay','pass_margin','grid_spacing_s','standing_start_loss','sc_headway_s','pit_service_s','team_stack_s','red_pause_s','damp_extra','wet_extra','damp_mismatch','wet_mismatch','dry_wet_penalty','wet_inter_penalty','damp_fullwet_penalty','tyre_cliff'):
        if not finite(c[k]) or c[k]<0:raise ValueError('Invalid '+k)
    if not finite(c.get('restart_age_penalty',0.)) or not 0<=c.get('restart_age_penalty',0.)<=6:raise ValueError('Invalid restart tyre sensitivity')
    if c['base_pace']<=0 or c['track_length_km']<=0 or c['fuel_start']<c['fuel_burn']*c['laps']:raise ValueError('Invalid pace, track or fuel')
    if not 0<=c['sc_pit_loss']<=c['pit_loss'] or not 0<=c['vsc_pit_loss']<=c['pit_loss']:raise ValueError('Caution pit loss exceeds green loss')
    if not all(t in c['compounds'] for t in (*DRY,'I','W')):raise ValueError('S/M/H/I/W compound models required')
    for t,m in c['compounds'].items():
        if type(m['dry']) is not bool or type(m['max_age']) is not int or m['max_age']<1 or any(not finite(m[k]) or m[k]<0 for k in ('offset','linear','quadratic')):raise ValueError('Invalid tyre '+t)
        if t in DRY and not m['dry'] or t in ('I','W') and m['dry']:raise ValueError('Wrong tyre class')
    if type(c['two_dry_compounds']) is not bool or not set(c['mandatory_dry'])<=set(DRY):raise ValueError('Invalid dry rule')
    if c.get('scenario_profile','random') not in ('historical','sc_finish','random','green'):raise ValueError('Unknown race scenario')
    if c.get('scenario_profile') in ('historical','sc_finish') and not c.get('historical'):raise ValueError('Historical event data missing')
    drivers=c['drivers']
    if not 2<=len(drivers)<=24:raise ValueError('Grid must have 2–24 cars')
    ids=[d['id'] for d in drivers];grids=[d['grid'] for d in drivers]
    if any(not isinstance(i,str) or not i or len(i)>20 for i in ids) or len(set(ids))!=len(ids) or set(grids)!=set(range(1,len(drivers)+1)) or any(type(i) is not int for i in grids):raise ValueError('Grid positions and IDs must be unique')
    if c['target'] not in ids:raise ValueError('Unknown target')
    for d in drivers:
        if not isinstance(d['team'],str) or not d['team'] or not finite(d['pace_offset']) or not -15<=d['pace_offset']<=15 or not finite(d['tyre_factor']) or not .1<=d['tyre_factor']<=5:raise ValueError('Invalid driver')
        if 'pit_loss' in d and (not finite(d['pit_loss']) or d['pit_loss']<0): raise ValueError('Invalid driver pit delta')
        for tyre,model in d.get('tyre_models',{}).items():
            if tyre not in c['compounds'] or set(model)-{'offset','linear','quadratic'} or any(not finite(v) or (k!='offset' and v<0) for k,v in model.items()):raise ValueError('Invalid driver tyre model')
        inv=d.get('inventory',c['inventory'])
        for t in c['compounds']:
            if not isinstance(inv.get(t),list) or any(type(a) is not int or a<0 or a>=c['compounds'][t]['max_age'] for a in inv[t]):raise ValueError('Invalid inventory '+d['id']+'/'+t)
        validate_plan(c,d['strategy'],inv,d.get('locked_start'))
    return c

def validate_plan(c,s,inventory=None,locked_start=None):
    p=s['pits'];t=s['compounds'];mode=s.get('mode','fixed')
    if mode not in ('fixed','adaptive') or not isinstance(p,list) or not isinstance(t,list) or len(t)!=len(p)+1 or any(type(x) is not int for x in p) or p!=sorted(set(p)) or len(p)>c['max_adaptive_stops'] or any(not 1<=x<c['laps'] for x in p):raise ValueError('Invalid plan')
    if any(x not in c['compounds'] for x in t):raise ValueError('Unknown compound')
    if locked_start and t[0]!=locked_start:raise ValueError('2021 qualifying tyre restriction: start on '+locked_start)
    inv=inventory if inventory is not None else c['inventory']
    if any(n>len(inv[k]) for k,n in Counter(t).items()):raise ValueError('Plan exceeds remaining tyre sets')
    b=[0,*p,c['laps']]
    inventory_copy={k:sorted(v) for k,v in inv.items()}
    # Planned tyres consumed in chronological order, lowest remaining age first.
    for a,z,k in zip(b,b[1:],t):
        age=inventory_copy[k].pop(0)
        if not c['min_stint']<=z-a or z-a+age>c['compounds'][k]['max_age']:raise ValueError('Plan exceeds stint/tyre age constraint')
    if c['two_dry_compounds'] and all(c['compounds'][k]['dry'] for k in t) and (len(set(t))<2 or (c['mandatory_dry'] and not set(t)&set(c['mandatory_dry']))):raise ValueError('Dry compound requirement not met')
    return True

def scenario(c,rng=None,profile=None):
    n=c['laps'];m=len(c['drivers'])
    x={'control':['GREEN']*n,'weather':['DRY']*n,'red_lap':None,'noise':[[0.]*n for _ in range(m)],'pit_noise':[[0.]*n for _ in range(m)],'wear':[1.]*m,'retire':[None]*m}
    profile=profile or c.get('scenario_profile') or ('random' if rng is not None else 'green')
    if profile in ('historical','sc_finish'):
        if 'historical' not in c:raise ValueError('Historical event data missing')
        h=c['historical']
        for e in h['control']:
            end=n if profile=='sc_finish' and e['kind']=='SC' and e['end']==n-1 else e['end']
            x['control'][e['start']-1:end]=[e['kind']]*(end-e['start']+1)
        x['retire']=[h['retire_after'][d['id']]+1 if d['id'] in h['retire_after'] else None for d in c['drivers']]
    if rng is None:return x
    i=0
    while profile=='random' and i<n:
        a=rng.random()
        kind='SC' if a<c['sc_probability'] else 'VSC' if a<c['sc_probability']+c['vsc_probability'] else 'GREEN'
        if kind=='GREEN':i+=1;continue
        key=kind.lower();d=rng.randint(c[key+'_min_laps'],c[key+'_max_laps'])
        x['control'][i:min(n,i+d)]=[kind]*min(d,n-i);i+=d
    if profile=='random' and rng.random()<c['rain_probability']:
        start=max(0,min(n-1,c['rain_start']-1+rng.randint(-c['rain_jitter'],c['rain_jitter'])))
        end=max(start,min(n-1,c['rain_end']-1+rng.randint(-c['rain_jitter'],c['rain_jitter'])))
        heavy=rng.random()<c['heavy_rain_probability']
        for i in range(start,end+1):x['weather'][i]='WET' if heavy and start+2<=i<=end-2 else 'DAMP'
    if profile=='random' and rng.random()<c['red_probability']:x['red_lap']=rng.randint(2,n-2)
    for j in range(m):
        x['wear'][j]=max(.1,rng.gauss(1,c['degradation_sigma']))
        x['noise'][j]=[rng.gauss(0,c['pace_sigma']) for _ in range(n)]
        x['pit_noise'][j]=[rng.gauss(0,c['pit_sigma']) for _ in range(n)]
        for lap in range(1,n+1):
            if profile=='random' and rng.random()<c['retirement_probability']:x['retire'][j]=lap;break
    return x

def weather_penalty(c,tyre,w):
    if w=='DRY':return 0. if tyre in DRY else c['dry_wet_penalty']*(1.4 if tyre=='W' else 1)
    if w=='DAMP':return c['damp_extra']+(c['damp_mismatch'] if tyre in DRY else c['damp_fullwet_penalty'] if tyre=='W' else 0.)
    return c['wet_extra']+(c['wet_mismatch'] if tyre in DRY else c['wet_inter_penalty'] if tyre=='I' else 0.)

def lap_pace(c,tyre,age,lap,weather,control,driver,wear=1.,noise=0.):
    t={**c['compounds'][tyre],**driver.get('tyre_models',{}).get(tyre,{})};fuel=max(0,c['fuel_start']-(lap-1)*c['fuel_burn'])
    degradation=driver['tyre_factor']*wear*(t['linear']*age+t['quadratic']*age*age)+c['tyre_cliff']*max(0,age-t['max_age']+1)**2
    wet=weather_penalty(c,tyre,weather)
    if control=='GREEN':factor=1.;extra=0.
    else:factor=.15 if control=='SC' else .45;extra=c['sc_lap_extra'] if control=='SC' else c['vsc_lap_extra']
    # Weather baseline remains under caution; mismatch and differential pace are damped.
    baseline=0 if weather=='DRY' else c['damp_extra'] if weather=='DAMP' else c['wet_extra']
    return max(1.,c['base_pace']+c['fuel_coefficient']*fuel+extra+baseline+factor*(driver['pace_offset']+t['offset']+degradation+wet-baseline)+noise+(c['standing_start_loss'] if lap==1 else 0))

def legal(c,used):
    if not c['two_dry_compounds']:return True
    if any(not c['compounds'][t]['dry'] for t in used):return True
    return len(set(used)&set(DRY))>=2 and (not c['mandatory_dry'] or bool(set(used)&set(c['mandatory_dry'])))

def progress(s,now):
    if s['phase']=='track':
        return s['laps']+max(0.,min(.999999,(now-s['track_start'])/max(.000001,s['track_end']-s['track_start'])))
    if s['phase']=='pit':return s['laps']+.999999
    return float(s['laps'])

def ahead_car(states,j,now):
    """Closest car physically ahead, including lapped traffic, excluding pit lane."""
    own=progress(states[j],now);best=None
    for k,s in enumerate(states):
        if k==j or s['phase']!='track':continue
        gap=(progress(s,now)-own)%1.
        if gap<1e-7:continue
        if best is None or gap<best[0]:best=(gap,k)
    return best

def pick_dry(c,s,remaining,planned=None,need_legal=False):
    available=[t for t in DRY if s['inv'][t]]
    if need_legal:available=[t for t in available if legal(c,s['used']+[t])]
    if not available:return None
    if planned in available:return planned
    def projected(t):
        age=min(s['inv'][t]);m=c['compounds'][t];n=max(1,min(remaining,m['max_age']-age))
        return m['offset']+s['driver']['tyre_factor']*(m['linear']*(age+(n-1)/2)+m['quadratic']*(age*age+age*(n-1)+(n-1)*(2*n-1)/6))+max(0,remaining-n)*.2
    return min(available,key=projected)

def choose_pit(c,s,lap,weather,control):
    """Causal policy: depends on observed state and declared plan, not future flags."""
    p=s['plan'];idx=s['next_plan'];remaining=c['laps']-lap
    if remaining<=0:return None,None,False
    if len(s['stops'])>=c['max_adaptive_stops']:return None,None,False
    scheduled=idx<len(p['pits']) and lap>=p['pits'][idx]
    early=idx<len(p['pits']) and control in ('SC','VSC') and 0<p['pits'][idx]-lap<=c['adaptive_window'] and s['stint_laps']+1>=c['min_stint'] and remaining>=c['min_stint']
    wanted=p['compounds'][idx+1] if idx<len(p['pits']) else None
    if p.get('mode','fixed')=='fixed':
        return (wanted,'scheduled',True) if scheduled and s['inv'].get(wanted,[]) else (None,None,scheduled)
    target='W' if weather=='WET' else 'I' if weather=='DAMP' else 'DRY'
    if target=='W' and s['tyre']!='W' and not s['inv']['W'] and s['inv']['I']:target='I'
    if target=='I' and s['tyre']!='I' and not s['inv']['I'] and s['inv']['W']:target='W'
    weather_mismatch=(target=='DRY' and s['tyre'] not in DRY) or (target!='DRY' and s['tyre']!=target)
    if weather_mismatch and remaining>=c['weather_min_remaining']:
        w=pick_dry(c,s,remaining,wanted,need_legal=not legal(c,s['used'])) if target=='DRY' else target if s['inv'].get(target) else None
        if target=='DRY' and w is None:w=pick_dry(c,s,remaining,wanted)
        if w:return w,'weather response',scheduled or early
    if remaining==1 and not legal(c,s['used']) and weather=='DRY':
        w=pick_dry(c,s,remaining,wanted,True)
        if w:return w,'mandatory compound',scheduled
    # A dry-plan milestone is deferred while an adequate wet tyre is fitted.
    if target!='DRY' and not weather_mismatch and s['age']+1<c['compounds'][s['tyre']]['max_age']:
        return None,None,False
    if scheduled and s['stint_laps']+1<c['min_stint'] and remaining>1 and s['age']+1<c['compounds'][s['tyre']]['max_age']:
        return None,None,False
    if scheduled or early or s['age']+1>=c['compounds'][s['tyre']]['max_age']:
        w=pick_dry(c,s,remaining,wanted) if target=='DRY' else target if s['inv'].get(target) else None
        if w:return w,'caution opportunity' if early and not scheduled else 'scheduled' if scheduled else 'tyre life',scheduled or early
        if scheduled:return None,None,True
    return None,None,False

def simulate_grid(c,plan=None,x=None,trace=False,commands=None):
    """Event-driven lap crossings; leader-lap indexed weather/race-control.
    Track progress between events is linear, not a sector/vehicle dynamics model.
    """
    if x is None:x=scenario(c)
    commands=commands or {}
    if any(type(k) is not int or not 1<=k<c['laps'] or v not in (*c['compounds'],'STAY') for k,v in commands.items()):raise ValueError('Invalid pit-wall command')
    drivers=c['drivers'];n=c['laps'];target=next(i for i,d in enumerate(drivers) if d['id']==c['target'])
    states=[];queue=[];seq=0;leader_laps=0;checkered=None;pit_busy={};red_done=False;events=[];sc_reformed=set()
    def push(t,j,kind):
        nonlocal seq
        seq+=1;heapq.heappush(queue,(t,seq,j,kind))
    for j,d in enumerate(drivers):
        p=copy.deepcopy(plan if j==target and plan is not None else d['strategy'])
        inv={k:sorted(v) for k,v in d.get('inventory',c['inventory']).items()}
        tyre=p['compounds'][0];age=inv[tyre].pop(0)
        s={'driver':d,'plan':p,'inv':inv,'tyre':tyre,'age':age,'stint_laps':0,'used':[],'laps':0,'phase':'waiting','next_plan':0,'last_cross':0.,'stops':[],'trace':[],'traffic_total':0.,'pit_total':0.,'status':'RUNNING','track_start':0.,'track_end':0.,'lap_start':0.}
        states.append(s);push(c['grid_spacing_s']*(d['grid']-1),j,'start')
    def conditions():
        i=min(n-1,leader_laps);return x['control'][i],x['weather'][i]
    def rank_now(j,now):
        ordered=sorted(range(len(states)),key=lambda k:(states[k]['status']=='DNF',-progress(states[k],now),states[k]['driver']['grid']))
        return ordered.index(j)+1
    def finish_cross(s,j,now):
        nonlocal leader_laps,checkered,red_done,queue
        s['laps']+=1;s['last_cross']=now;s['used'].append(s['lap_tyre'])
        if s['laps']>leader_laps:
            leader_laps=s['laps']
            if leader_laps==n and checkered is None:checkered=now
        if trace:
            control,weather=conditions()
            s['trace'].append({'lap':s['laps'],'compound':s['lap_tyre'],'age':s['lap_age'],'lap_s':now-s['lap_start'],'clean_s':s['clean_s'],'elapsed_s':now,'track_start_s':s['track_start'],'track_end_s':s['track_end'],'position':0,'fuel_kg':max(0,c['fuel_start']-(s['laps']-1)*c['fuel_burn']),'pit_s':s['lap_pit'],'traffic_s':s['lap_traffic'],'control':s['lap_control'],'weather':s['lap_weather']})
        s['age']+=1;s['stint_laps']+=1
        if s.get('new_tyre'):
            s['tyre'],s['age']=s.pop('new_tyre');s['stint_laps']=0
        s['phase']='waiting'
        if trace:s['trace'][-1]['position']=rank_now(j,now)
        if checkered is not None:
            s['phase']='done';s['status']='FINISHED'
        else:push(now,j,'start')
        if checkered is None and leader_laps>=2 and x['control'][leader_laps-1]=='SC' and s['laps']==leader_laps and leader_laps not in sc_reformed:
            sc_reformed.add(leader_laps)
            restart=x['control'][leader_laps]=='GREEN'
            if restart or x['control'][leader_laps-2]=='SC':
                # Approximate bunching for running cars completing the same lap:
                # shrink time gaps progressively, then form a headway at restart.
                # Lapped cars keep their completed distances; no regulatory unlapping.
                eligible=sorted((k for k,q in enumerate(states) if k!=j and q['status']=='RUNNING' and q['laps']==leader_laps-1 and q['phase']=='track'),key=lambda k:states[k]['track_end'])
                new_times={};previous=now
                for k in eligible:
                    q=states[k]
                    gap=max(0.,q['track_end']-now)
                    t=max(previous+c['sc_headway_s'],now+(0. if restart else .4*gap),q['track_start']+.01)
                    new_times[k]=t;previous=t
                if new_times:
                    queue=[(new_times[k] if k in new_times and kind=='arrive' else t,o,k,kind) for t,o,k,kind in queue];heapq.heapify(queue)
                    for k,t in new_times.items():states[k]['track_end']=t
                if trace and restart:events.append({'type':'RESTART','leader_lap':leader_laps,'time_s':now,'compressed_cars':len(eligible)})
        # Single abstract suspension at leader lap boundary. Clock shifts for
        # every pending event; on-track progress stays frozen; no free tyre changes.
        if checkered is None and not red_done and x['red_lap']==leader_laps:
            red_done=True;pause=c['red_pause_s']
            queue=[(t+pause,o,k,e) for t,o,k,e in queue];heapq.heapify(queue)
            for q in states:
                if q['phase']=='track':q['track_start']+=pause;q['track_end']+=pause
            for k in pit_busy:pit_busy[k]+=pause
            if trace:events.append({'type':'RED','leader_lap':leader_laps,'time_s':now,'duration_s':pause})
    while queue:
        now,_,j,kind=heapq.heappop(queue);s=states[j];d=s['driver']
        if s['status']!='RUNNING':continue
        control,weather=conditions();lap=s['laps']+1
        if kind=='start':
            if checkered is not None:
                s['phase']='done';s['status']='FINISHED';continue
            if x['retire'][j]==lap:
                s['phase']='done';s['status']='DNF'
                if trace:events.append({'type':'DNF','driver':d['id'],'lap':lap,'time_s':now})
                continue
            clean=lap_pace(c,s['tyre'],s['age'],lap,weather,control,d,x['wear'][j],x['noise'][j][lap-1])
            # Optional hypothetical cold-tyre recovery on a green restart; not fitted.
            if control=='GREEN' and s.get('lap_control')=='SC' and s['tyre'] in DRY:
                clean+=c.get('restart_age_penalty',0.)*max(0.,(s['age']-20)/20.)
            delay=0.;duration=clean
            nearest=ahead_car(states,j,now)
            if nearest:
                gap,other=nearest;other_state=states[other];gap_s=gap*c['base_pace']
                if control=='GREEN' and gap_s<c['traffic_window']:
                    other_pace=other_state.get('clean_s',clean)
                    if other_pace-clean<c['pass_margin']:
                        delay=c['traffic_max_delay']*(1-gap_s/c['traffic_window']);duration+=delay
                # Under caution, approximate no passing for nearby same-lap cars
                # and SC compression without making a car run faster than catchup bound.
                if control!='GREEN' and other_state['laps']==s['laps']:
                    desired=other_state['track_end']+(c['sc_headway_s'] if control=='SC' else max(c['sc_headway_s'],gap_s))
                    if control=='SC' and gap_s<=c['base_pace']*.5:duration=max(clean*(1-c['sc_catchup_fraction']),min(duration,desired-now))
                    duration=max(duration,desired-now)
            s.update(phase='track',track_start=now,track_end=now+duration,lap_start=(now if lap==1 else s['last_cross']),clean_s=clean,lap_pit=0.,lap_traffic=delay,lap_tyre=s['tyre'],lap_age=s['age'],lap_control=control,lap_weather=weather)
            s['traffic_total']+=delay;push(now+duration,j,'arrive')
        elif kind=='arrive':
            tyre,reason,consume=(None,None,False) if checkered is not None else choose_pit(c,s,lap,weather,control)
            if j==target and lap in commands and checkered is None:
                command=commands[lap]
                if command=='STAY':tyre=None;reason=None
                else:
                    if not s['inv'].get(command):raise ValueError('No available '+command+' tyre set at lap '+str(lap))
                    tyre=command;reason='pit-wall override'
                if trace:events.append({'type':'COMMAND','driver':d['id'],'lap':lap,'command':command,'time_s':now})
            if consume:s['next_plan']+=1
            if tyre is not None:
                if not s['inv'][tyre]:raise RuntimeError('Inventory invariant failed')
                age=s['inv'][tyre].pop(0);s['new_tyre']=(tyre,age)
                base=c['sc_pit_loss'] if control=='SC' else c['vsc_pit_loss'] if control=='VSC' else d.get('pit_loss',c['pit_loss'])
                wait=max(0.,pit_busy.get(d['team'],0.)-now)
                loss=max(0.,base+x['pit_noise'][j][lap-1])+wait
                pit_busy[d['team']]=now+wait+c['pit_service_s']+c['team_stack_s']
                s['phase']='pit';s['lap_pit']=loss;s['pit_total']+=loss
                s['stops'].append({'lap':lap,'from':s['tyre'],'to':tyre,'used_age':age,'control':control,'weather':weather,'loss_s':loss,'stack_s':wait,'reason':reason,'time_s':now})
                if trace:events.append({'type':'PIT','driver':d['id'],**s['stops'][-1]})
                push(now+loss,j,'pitexit')
            else:finish_cross(s,j,now)
        elif kind=='pitexit':finish_cross(s,j,now)
    # Finishers and retirees are ordered by completed distance then time;
    # race-distance rule disqualifications listed after legal results.
    for s in states:
        s['legal']=s['status']!='FINISHED' or legal(c,s['used'])
    max_laps=max(s['laps'] for s in states);threshold=math.floor(.9*max_laps)
    order=sorted(range(len(states)),key=lambda k:(not states[k]['legal'],-states[k]['laps'],states[k]['last_cross'],states[k]['driver']['grid']))
    standings=[]
    for pos,k in enumerate(order,1):
        s=states[k];d=s['driver']
        standings.append({'position':pos,'driver':d['id'],'team':d['team'],'grid':d['grid'],'laps':s['laps'],'time_s':s['last_cross'],'status':'DSQ' if not s['legal'] else s['status'],'classified':s['legal'] and s['laps']>=threshold and s['laps']>0,'legal':s['legal'],'stops':s['stops'],'traffic_s':s['traffic_total'],'pit_s':s['pit_total'],'used_compounds':list(dict.fromkeys(s['used']))})
    t=next(r for r in standings if r['driver']==c['target']);winner=next((r for r in standings if r['status']=='FINISHED'),None)
    return {'target':t,'standings':standings,'winner':winner['driver'] if winner else None,'checkered_s':checkered,'events':events,'traces':{s['driver']['id']:s['trace'] for s in states} if trace else {}}

def candidates(c,max_stops):
    target=next(d for d in c['drivers'] if d['id']==c['target']);inv=target.get('inventory',c['inventory'])
    n=c['laps'];low=c['min_stint'];step=c['grid_step']
    for stops in range(0 if not c['two_dry_compounds'] else 1,max_stops+1):
        for pits in itertools.combinations(range(low,n-low+1,step),stops):
            b=[0,*pits,n]
            if min(z-a for a,z in zip(b,b[1:]))<low:continue
            for tyres in itertools.product(DRY,repeat=stops+1):
                s={'compounds':list(tyres),'pits':list(pits),'mode':'fixed'}
                try:validate_plan(c,s,inv,target.get('locked_start'))
                except ValueError:continue
                yield s

def fast_cost(c,s):
    # No traffic, wet decisions or opponent effects. Exact green clean tyre
    # sum including used starting sets; a deliberately cheap screening proxy.
    d=next(d for d in c['drivers'] if d['id']==c['target']);inv={k:sorted(v) for k,v in d.get('inventory',c['inventory']).items()}
    n=c['laps'];b=[0,*s['pits'],n]
    cost=n*(c['base_pace']+d['pace_offset'])+c['fuel_coefficient']*(n*c['fuel_start']-c['fuel_burn']*n*(n-1)/2)+c['standing_start_loss']+len(s['pits'])*d.get('pit_loss',c['pit_loss'])
    for a,z,t in zip(b,b[1:],s['compounds']):
        m={**c['compounds'][t],**d.get('tyre_models',{}).get(t,{})};start=inv[t].pop(0);length=z-a;sum_i=length*(length-1)/2;sum_i2=length*(length-1)*(2*length-1)/6
        cost+=length*m['offset']+d['tyre_factor']*(m['linear']*(length*start+sum_i)+m['quadratic']*(length*start*start+2*start*sum_i+sum_i2))
    return cost

def wilson(count,n):
    z=1.959963984540054;p=count/n;den=1+z*z/n;mid=(p+z*z/(2*n))/den;half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return [max(0.,mid-half),min(1.,mid+half)]

def metrics(rows,plan,risk,objective):
    n=len(rows);pos=[r['target']['position'] for r in rows];legal_n=sum(r['target']['legal'] for r in rows);finish=[r['target']['time_s'] for r in rows if r['target']['status']=='FINISHED' and r['target']['laps']==max(q['laps'] for q in r['standings'])]
    w=sum(r['winner']==r['target']['driver'] for r in rows);pod=sum(r['target']['status']=='FINISHED' and r['target']['position']<=3 for r in rows)
    dnf=sum(r['target']['status']=='DNF' for r in rows);m=statistics.mean(pos);sd=statistics.pstdev(pos)
    # Race time is conditional on completing leader distance; it is not used
    # by rank objective. For time objective, penalize failure to finish distance.
    times=[r['target']['time_s'] if r['target']['status']=='FINISHED' and r['target']['laps']==max(q['laps'] for q in r['standings']) else ((r['checkered_s'] if r['checkered_s'] is not None else 10000.)+360.+90*max(0,max(q['laps'] for q in r['standings'])-r['target']['laps'])) for r in rows]
    score=m+risk*sd if objective=='position' else statistics.mean(times)+risk*statistics.pstdev(times)
    return {'plan':plan,'mean_position':m,'sd_position':sd,'p10_position':percentile(pos,.1),'p90_position':percentile(pos,.9),'win_probability':w/n,'win_ci95':wilson(w,n),'podium_probability':pod/n,'podium_ci95':wilson(pod,n),'dnf_probability':dnf/n,'legal_probability':legal_n/n,'full_distance_finish_probability':len(finish)/n,'mean_finish_time_s':statistics.mean(finish) if finish else None,'score':score,'samples':n,'positions':pos}

def slim(run):
    # Keep only fields needed by statistics; avoid storing all traces and stops
    # for thousands of Monte Carlo evaluations.
    t=run['target'];return {'target':{k:t[k] for k in ('driver','position','status','legal','time_s','laps')},'standings':[{'laps':s['laps']} for s in run['standings']],'winner':run['winner'],'checkered_s':run['checkered_s']}

def optimize_grid(c,max_stops=2,samples=72,shortlist=12,seed=27,risk=.25,objective='position',adaptive=True):
    validate_grid(c)
    if type(max_stops) is not int or not 1<=max_stops<=3 or type(samples) is not int or not 8<=samples<=500 or type(shortlist) is not int or not 2<=shortlist<=30 or type(seed) is not int or not finite(risk) or not 0<=risk<=3 or objective not in ('position','time') or type(adaptive) is not bool:raise ValueError('Invalid optimization settings')
    start=time.perf_counter();ranked=sorted(((fast_cost(c,s),s) for s in candidates(c,max_stops)),key=lambda a:a[0])
    if not ranked:raise ValueError('No feasible strategies')
    # Diversify by stop count and compound sequence; screen by cheap exact green sum.
    selected=[];keys=set()
    def add(s):
        key=(tuple(s['pits']),tuple(s['compounds']))
        if key not in keys:keys.add(key);selected.append(s)
    for stops in range(1,max_stops+1):
        for _,s in ranked:
            if len(s['pits'])==stops:add(s);break
    diversity=set()
    for _,s in ranked:
        key=tuple(s['compounds'])
        if key not in diversity:
            diversity.add(key);add(s)
        if len(selected)>=shortlist//2:break
    for _,s in ranked:
        if len(selected)>=shortlist:break
        add(s)
    if c.get('scenario_profile') in ('historical','sc_finish'):
        for event in c['historical']['control']:
            when=event['start']
            # Explicit hindsight benchmark: add the best green-screened feasible
            # plan whose pit window includes this observed caution.
            for _,s in ranked:
                if when in s['pits'] or any(abs(q-when)<=1 for q in s['pits']):
                    add(s);break
        # Exact historical control-lap pit schedules (grid discretization may miss them).
        target=next(d for d in c['drivers'] if d['id']==c['target'])
        base=target['strategy']
        for lap in (36,53):
            if lap>=c['laps'] or lap in base['pits'] or len(base['pits'])>=max_stops:continue
            ix=sum(z<lap for z in base['pits'])
            for tyre in DRY:
                p={'pits':sorted(base['pits']+[lap]),'compounds':base['compounds'][:ix+1]+[tyre]+base['compounds'][ix+1:],'mode':'fixed'}
                try:validate_plan(c,p,target.get('inventory',c['inventory']),target.get('locked_start'));add(p)
                except ValueError:pass
    plans=[]
    for s in selected:
        plans.append(s)
        if adaptive:plans.append({**s,'mode':'adaptive'})
    baseline=copy.deepcopy(next(d['strategy'] for d in c['drivers'] if d['id']==c['target']))
    if baseline not in plans:plans.append(baseline)
    rng=random.Random(seed);scenarios=[scenario(c,rng) for _ in range(samples)]
    # Successive halving with common scenarios (paired), at least 4 survivors.
    batch=min(samples,max(8,samples//4));records=[{'plan':p,'rows':[]} for p in plans];archive=[]
    count=0
    while records:
        for rec in records:
            for x in scenarios[len(rec['rows']):batch]:
                rec['rows'].append(slim(simulate_grid(c,rec['plan'],x)));count+=1
            rec['metrics']=metrics(rec['rows'],rec['plan'],risk,objective)
        records.sort(key=lambda r:(1-r['metrics']['legal_probability'],r['metrics']['score']))
        if batch==samples:break
        keep=max(4,(len(records)+1)//2);archive.extend(r['metrics'] for r in records[keep:]);records=records[:keep];batch=min(samples,batch*2)
    results=[r['metrics'] for r in records];winner=results[0]['plan']
    # Independent holdout is shared by winning plan and configured baseline;
    # evaluate paired rank differences (positive = improvement).
    rng2=random.Random(seed+1_000_003);hold_scenarios=[scenario(c,rng2) for _ in range(samples)]
    winning=[slim(simulate_grid(c,winner,x)) for x in hold_scenarios]
    baseline_rows=[slim(simulate_grid(c,baseline,x)) for x in hold_scenarios]
    diffs=[b['target']['position']-w['target']['position'] for b,w in zip(baseline_rows,winning)]
    mean=statistics.mean(diffs);se=statistics.stdev(diffs)/math.sqrt(len(diffs)) if len(diffs)>1 else 0.
    hold=metrics(winning,winner,risk,objective);base=metrics(baseline_rows,baseline,risk,objective)
    demo_scenario=scenario(c,profile='green')
    reference_scenario=scenario(c,profile=c.get('scenario_profile','green'))
    reference=simulate_grid(c,winner,reference_scenario,trace=True)
    demo=simulate_grid(c,winner,demo_scenario,trace=True)
    example=simulate_grid(c,winner,hold_scenarios[0],trace=True)
    return {'candidates':len(ranked),'screened_in':len(plans),'simulations':count+2*samples,'samples':samples,'seed':seed,'objective':objective,'risk':risk,'results':results,'screened_out':archive,'holdout':hold,'baseline_holdout':base,'paired_position_improvement':mean,'paired_mean_approx_ci95':[mean-1.96*se,mean+1.96*se],'best_trace':demo,'reference_trace':reference,'reference_scenario':{'control':reference_scenario['control'],'weather':reference_scenario['weather'],'red_lap':reference_scenario['red_lap']},'scenario_profile':c.get('scenario_profile','random'),'example_trace':example,'example_scenario':{'control':hold_scenarios[0]['control'],'weather':hold_scenarios[0]['weather'],'red_lap':hold_scenarios[0]['red_lap']},'wall_s':time.perf_counter()-start}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',type=Path,default=DEFAULT);p.add_argument('--profile',choices=['historical','sc_finish','random','green']);p.add_argument('--target');p.add_argument('--samples',type=int,default=72);p.add_argument('--max-stops',type=int,default=2);p.add_argument('--shortlist',type=int,default=12);p.add_argument('--seed',type=int,default=27);p.add_argument('--risk',type=float,default=.25);p.add_argument('--objective',choices=['position','time'],default='position');p.add_argument('--fixed-only',action='store_true');p.add_argument('--output',type=Path,default=ROOT/'results'/'grid');a=p.parse_args()
    c=load_grid(a.config)
    if a.profile:c['scenario_profile']=a.profile
    if a.target:c['target']=a.target
    r=optimize_grid(c,a.max_stops,a.samples,a.shortlist,a.seed,a.risk,a.objective,not a.fixed_only);a.output.mkdir(parents=True,exist_ok=True)
    (a.output/'optimization.json').write_text(json.dumps(r,indent=2,allow_nan=False),encoding='utf-8')
    for label,trace in [('green',r['best_trace']),('reference',r['reference_trace']),('scenario',r['example_trace'])]:
        with (a.output/(label+'_standings.csv')).open('w',newline='',encoding='utf-8') as f:
            fields=['position','driver','team','grid','laps','time_s','status','classified','legal','traffic_s','pit_s'];w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(trace['standings'])
        with (a.output/(label+'_target_laps.csv')).open('w',newline='',encoding='utf-8') as f:
            rows=trace['traces'][c['target']]
            if rows:w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
    print(f"{c['name']} | {len(c['drivers'])} drivers | {r['candidates']} feasible plans | {r['simulations']} full-grid MC races")
    print('Selected:',r['holdout']['plan'],'Independent mean position:',round(r['holdout']['mean_position'],3),'Baseline:',round(r['baseline_holdout']['mean_position'],3))
    print('Paired improvement:',round(r['paired_position_improvement'],3),'95% approximate interval:',r['paired_mean_approx_ci95'],'runtime:',round(r['wall_s'],2),'s')
if __name__=='__main__':main()
