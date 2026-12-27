"""2027 season configuration and race-qualifying event generator.
Race simulation and stochastic optimization reuse grid_engine. Model, not telemetry.
"""
from __future__ import annotations
import copy,json,math,random,re
from grid_engine import ROOT,SYNTHETIC,load_grid,validate_grid,validate_plan,lap_pace,DRY,finite
SEASON=ROOT/'data'/'season_2027.json'
def season_data():
    return json.loads(SEASON.read_text(encoding='utf-8'))

def circuit_by_id(track):
    return next((c for c in season_data()['calendar'] if c['id']==track),None)

def clean_roster(raw):
    if not isinstance(raw,list) or len(raw)!=22:
        raise ValueError('The 2027 grid must have exactly 22 drivers.')
    out=[]
    for item in raw:
        if not isinstance(item,dict):raise ValueError('Invalid driver')
        d={k:item.get(k) for k in ('id','name','number','team','color','grid','pace_offset','tyre_factor')}
        for key,maxlen in [('id',5),('name',60),('number',5),('team',40)]:
            if not isinstance(d[key],str) or not d[key].strip() or len(d[key])>maxlen:raise ValueError('Invalid driver '+key)
            d[key]=d[key].strip()
        if not re.fullmatch(r'[A-Z0-9]{2,5}',d['id']):raise ValueError('Driver code must contain 2–5 uppercase letters or numbers')
        if not isinstance(d['color'],str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',d['color']):raise ValueError('Invalid team color')
        if type(d['grid']) is not int or not finite(d['pace_offset']) or not -5<=d['pace_offset']<=8 or not finite(d['tyre_factor']) or not .5<=d['tyre_factor']<=2:raise ValueError('Driver pace range -5 to 8 s; tyre factor 0.5 to 2')
        out.append(d)
    if len({d['id'] for d in out})!=22 or {d['grid'] for d in out}!=set(range(1,23)):raise ValueError('Driver codes and grid positions must be unique')
    return sorted(out,key=lambda d:d['grid'])

def circuit_laps(track):
    return math.floor((260 if track['id']=='monaco' else 290)/track['length_km'])+1

def build_config(req):
    s=season_data();t=circuit_by_id(req.get('track','bahrain'))
    if not t:raise ValueError('Unknown circuit')
    drivers=clean_roster(req.get('drivers',s['drivers']))
    c=load_grid(SYNTHETIC)
    laps=req.get('laps',circuit_laps(t))
    if type(laps) is not int or not 10<=laps<=100:raise ValueError('Race laps must be 10–100')
    pace=req.get('base_pace',t['quali_base_s']+3.0)
    if not finite(pace) or not 50<=pace<=180:raise ValueError('Base race pace must be 50–180 seconds')
    profile=req.get('profile','random')
    if profile not in ('green','random'):raise ValueError('Unknown race profile')
    c.update(name=f"2027 {t['gp']} Grand Prix",laps=laps,base_pace=pace,track_length_km=t['length_km'],
             fuel_burn=round(104/laps,3),fuel_start=105.0,scenario_profile=profile,
             rain_start=max(1,int(laps*.4)),rain_end=max(1,int(laps*.72)),rain_probability=req.get('rain_probability',0.0),
             pit_loss=req.get('pit_loss',22.0),min_stint=3,grid_step=2,drivers=drivers,target=req.get('target',drivers[0]['id']))
    c['sc_pit_loss']=min(12.,c['pit_loss']);c['vsc_pit_loss']=min(16.,c['pit_loss'])
    c['fuel_coefficient']=.03
    c['compounds']['S']['max_age']=max(30,math.ceil(laps*.4))
    c['compounds']['M']['max_age']=max(43,math.ceil(laps*.65))
    c['compounds']['H']['max_age']=max(57,math.ceil(laps*.8))
    for a in ('I','W'):c['compounds'][a]['max_age']=max(57,laps)
    for d in drivers:
        # Always feasible two-compound reference plan, independently of grid placement.
        pit=round(laps*.43);d['strategy']={'compounds':['M','H'],'pits':[pit],'mode':'adaptive'}
    validate_grid(c)
    return c,t

def checked_seed(req):
    seed=req.get('seed',27)
    if type(seed) is not int or not 0<=seed<=10**9:raise ValueError('Seed must be integer 0–1,000,000,000')
    return seed

def split_sectors(t,duration):
    # Approximate synthetic sectors of a lap; no official timing loop positions.
    f=(.32,.35,.33)
    a=round(duration*f[0],3);b=round(duration*f[1],3)
    return [a,b,round(duration-a-b,3)]

def qualifying(req):
    c,t=build_config(req);seed=checked_seed(req);rng=random.Random(seed)
    tyre=req.get('quali_tyre','S')
    if tyre not in DRY:raise ValueError('Qualifying tyre must be S, M or H')
    base=req.get('quali_pace',t['quali_base_s'])
    if not finite(base) or not 45<=base<=180:raise ValueError('Invalid qualifying pace')
    eligible=[d['id'] for d in c['drivers']];drivers={d['id']:d for d in c['drivers']}
    stages=[];eliminated=[];start=0.
    for k,minutes in enumerate((18,15,13),1):
        deadline=start+minutes*60
        runs=[];prior={};launches=[]
        for i,id in enumerate(eligible):
            d=drivers[id];compound=tyre if id==c['target'] else 'S';offset=c['compounds'][compound]['offset']
            nominal=base+d['pace_offset']+offset
            out=max(45.,nominal*1.15);inlap=max(45.,nominal*1.12)
            # Stagger starts; second attempt towards the end with track-evolution benefit.
            first=start+8+i*2.8+rng.uniform(0,10)
            second=max(first+out+nominal+inlap+24,deadline-out-24-rng.uniform(0,35))
            for j,leave in enumerate((first,second),1):
                fly_start=leave+out
                if fly_start>=deadline:continue
                evolution=.65*max(0,min(1,(fly_start-start)/(deadline-start)))
                near=sum(abs(fly_start-u)<2.2 for u in launches)
                traffic=min(.45,near*.13)
                time_s=round(max(45.,nominal-evolution+traffic+rng.gauss(0,.20)),3)
                fly_end=fly_start+time_s;arrive=fly_end+inlap
                launches.append(fly_start)
                run=dict(driver=id,attempt=j,compound=compound,leave_s=round(leave,3),fly_start_s=round(fly_start,3),fly_end_s=round(fly_end,3),in_end_s=round(arrive,3),lap_s=time_s,sectors=split_sectors(t,time_s),traffic_s=round(traffic,3))
                runs.append(run)
                best=prior.get(id)
                if best is None or (time_s,fly_end)<(best['lap_s'],best['fly_end_s']):prior[id]=run
        ordered=sorted(eligible,key=lambda id:(prior[id]['lap_s'] if id in prior else math.inf,prior[id]['fly_end_s'] if id in prior else math.inf))
        count=6 if k<=2 else 0
        cut=ordered[-count:] if count else []
        stage_end=max([deadline]+[r['fly_end_s'] for r in runs])
        stages.append(dict(name=f'Q{k}',start_s=start,deadline_s=deadline,end_s=stage_end,runs=sorted(runs,key=lambda r:r['leave_s']),eligible=eligible[:],classification=[dict(driver=id,position=i+1,best_s=prior[id]['lap_s'] if id in prior else None,eliminated=id in cut) for i,id in enumerate(ordered)]))
        if count:eliminated.append(cut);eligible=ordered[:-count]
        else:eligible=ordered
        start=stage_end+420
    order=eligible+eliminated[1]+eliminated[0]
    return dict(stages=stages,grid=[dict(driver=id,grid=i+1) for i,id in enumerate(order)],duration_s=stages[-1]['end_s'],seed=seed,track=t['id'])
