"""Pass real observed neighbour geometry through the original frozen NewtonNet.

No SFR labels or outcome associations are read. Original force weights are frozen.
"""
from pathlib import Path
import json,hashlib
import numpy as np
import pandas as pd
from newton_bridge import NewtonBridge
ROOT=Path(__file__).resolve().parents[1]
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
HOST=['Mr','log_mass','z','log_radius','fiber_fraction_r']
GEOMETRY=['ln1p_n_neighbors','log_min_rp','log_sum_massratio','mean_log_rp','mean_dv_over500','angular_A2']
FEATURES={'B':['Mr'],'C0':HOST,'C1':HOST+GEOMETRY,'C2':HOST+GEOMETRY+['log_tide_analytic'],'C3':HOST+GEOMETRY+['log_tide_newtonnet']}

def main():
 pairs=pd.read_parquet(ROOT/'data/candidate_pairs.parquet')
 host=pd.read_parquet(ROOT/'data/eligible_hosts.parquet')
 p=pairs.loc[pairs.primary_angular_cut].copy().reset_index(drop=True)
 bridge=NewtonBridge()
 n=np.column_stack([p.east_unit,p.north_unit,np.zeros(len(p))])
 q=bridge.stellar_tidal_proxy(p.mass_target_solar.to_numpy(),p.mass_neighbor_solar.to_numpy(),p.projected_sep_kpc.to_numpy(),p.radius_target_kpc.to_numpy(),n_unit3=n)
 assert q['in_original_training_domain'].all()
 for label,key in [('analytic','tensor_analytic_dimensionless'),('newtonnet','tensor_newtonnet_dimensionless')]:
  for i in range(3):
   for j in range(3):p[f'tensor_{label}_{i}{j}']=q[key][:,i,j]
 p['acceleration_newtonnet_km_s2']=q['acceleration_km_s2']
 p['radial_tide_newtonnet_km2_s2_per_kpc2']=q['tidal_radial_km2_s2_per_kpc2']
 p['in_original_training_domain']=q['in_original_training_domain']
 rows=[]
 for target,part in p.groupby('target_id',sort=False):
  t={}
  for label in ['analytic','newtonnet']:
   tensor=part[[f'tensor_{label}_{i}{j}' for i in range(3) for j in range(3)]].sum(axis=0).to_numpy().reshape(3,3)
   t[f'tide_Q_{label}']=np.linalg.norm(tensor)
   assert t[f'tide_Q_{label}']>0
   t[f'log_tide_{label}']=np.log10(t[f'tide_Q_{label}'])
   for i in range(3):
    for j in range(3):t[f'summed_tensor_{label}_{i}{j}']=tensor[i,j]
  cos2=part.east_unit**2-part.north_unit**2;sin2=2*part.east_unit*part.north_unit
  rows.append({'objID':target,**t,'n_neighbors':len(part),'ln1p_n_neighbors':np.log1p(len(part)),
  'log_min_rp':np.log10(part.projected_sep_kpc.min()),'log_sum_massratio':np.log10(part.mass_ratio.sum()),
  'mean_log_rp':np.log10(part.projected_sep_kpc).mean(),'mean_dv_over500':part.delta_v_kms.mean()/500,
  'angular_A2':np.hypot(cos2.mean(),sin2.mean()),'min_theta_arcsec':part.theta_arcsec.min(),
  'max_radius_over_sep':part.target_radius_over_separation.max()})
 features=host.merge(pd.DataFrame(rows),on='objID',how='inner',validate='one_to_one')
 features['log_mass']=features.lgm_tot_p50
 features['log_radius']=np.log10(features.radius_kpc)
 for cols in FEATURES.values():assert np.isfinite(features[cols].to_numpy()).all()
 assert features.objID.is_unique
 group_sets={s:set(features.loc[features.split==s,'component_id']) for s in ['train','validation','test']}
 assert not(group_sets['train']&group_sets['validation'] or group_sets['train']&group_sets['test'] or group_sets['validation']&group_sets['test'])
 delta=features.log_tide_newtonnet-features.log_tide_analytic
 rel=features.tide_Q_newtonnet/features.tide_Q_analytic-1
 assert np.max(np.abs(rel))<1e-8
 path=ROOT/'data/coupling_features.parquet';features.to_parquet(path,index=False)
 p.to_parquet(ROOT/'data/primary_pairs_with_tensors.parquet',index=False)
 result={'status':'features_complete_without_sfr','n_targets':len(features),'n_directed_primary_pairs':len(p),
 'feature_groups':FEATURES,'feature_counts':{k:len(v) for k,v in FEATURES.items()},'split_counts':features.split.value_counts().to_dict(),
 'component_counts':features.groupby('split').component_id.nunique().to_dict(),
 'features_sha256':digest(path),'preparation_source_sha256':digest(__file__),'bridge_source_sha256':digest(ROOT/'src/newton_bridge.py'),
 'bridge_verification_sha256':digest(ROOT/'results/newton_bridge_verification.json'),
 'original_newton_metadata':bridge.metadata(),'all_pairs_in_original_training_domain':bool(q['in_original_training_domain'].all()),
 'relative_Q_max_abs_difference':float(np.max(np.abs(rel))),'log_Q_max_abs_difference_dex':float(np.max(np.abs(delta))),
 'log_Q_quantiles':np.quantile(features.log_tide_analytic,[0,.01,.25,.5,.75,.99,1]).tolist(),
 'feature_Q_is_norm_of_summed_tensor':True,'SFR_not_loaded':True,'no_neighbors_not_labeled_isolated':True}
 (ROOT/'results/feature_preparation.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
 print(json.dumps({k:v for k,v in result.items() if k!='original_newton_metadata'},indent=2))
if __name__=='__main__':main()
