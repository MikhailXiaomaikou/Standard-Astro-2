"""Fixed paired whole-component bootstrap and protocol-specified diagnostics."""
from pathlib import Path
import json,hashlib
import numpy as np
import pandas as pd
from train_coupled_models import metrics,digest,save_json
ROOT=Path(__file__).resolve().parents[1]

def bootstrap(frame,groupcol,n,seed,columns):
 codes,unique=pd.factorize(frame[groupcol],sort=True);ng=len(unique);rng=np.random.default_rng(seed)
 counts=np.zeros((n,ng),dtype=int)
 for k in range(n):counts[k]=np.bincount(rng.integers(0,ng,ng),minlength=ng)
 ns=np.bincount(codes,minlength=ng);denom=counts@ns
 ans={};y=frame.observed_log_sfr.to_numpy()
 for name in columns:
  e=frame[name].to_numpy()-y;sa=np.bincount(codes,weights=np.abs(e),minlength=ng);ss=np.bincount(codes,weights=e*e,minlength=ng)
  ans[name]={'mae_dex':counts@sa/denom,'rmse_dex':np.sqrt(counts@ss/denom)}
 return ans,ng

def main():
 point=json.loads((ROOT/'results/model_metrics.json').read_text());freeze=json.loads((ROOT/'models/FROZEN.json').read_text())
 assert digest(ROOT/'models/FROZEN.json')==point['freeze_sha256']
 for rel,h in {**freeze['inputs_sha256'],**freeze['source_sha256'],**freeze['model_sha256']}.items():assert digest(ROOT/rel)==h,rel
 assert digest(ROOT/'results/test_predictions.csv')==point['predictions_sha256']
 df=pd.read_csv(ROOT/'results/test_predictions.csv',dtype={'objID':str,'component_id':str,'plate':str});names=list(point['metrics'])
 boots,ng=bootstrap(df,'component_id',1000,20261005,names)
 comparisons={};pairs=[('ridge','B','C0'),('ridge','C0','C1'),('ridge','C1','C2'),('ridge','C0','C3'),('ridge','C2','C3'),('mlp','C0','C1'),('mlp','C1','C2'),('mlp','C0','C3'),('mlp','C2','C3')]
 def make_comparisons(bs):
  out={}
  for family,a,b in pairs:
   na=f'{family}_{a}';nb=f'{family}_{b}';row={}
   for metric in ['mae_dex','rmse_dex']:
    row[metric]={'difference':point['metrics'][na][metric]-point['metrics'][nb][metric],
      'ci95':np.quantile(bs[na][metric]-bs[nb][metric],[.025,.975]).tolist()}
   out[f'{family}_{a}_minus_{b}']=row
  return out
 comparisons=make_comparisons(boots)
 nplates=int(df.plate.nunique());plate=None
 if nplates>=20:
  pb,_=bootstrap(df,'plate',500,20261007,names);plate=make_comparisons(pb)
 seed_diffs={str(s):point['metrics'][f'mlp_C1_seed{s}']['mae_dex']-point['metrics'][f'mlp_C2_seed{s}']['mae_dex'] for s in [6173,14973,27183]}
 prim=comparisons['ridge_C1_minus_C2']['mae_dex'];secondary=comparisons['mlp_C1_minus_C2']['mae_dex']
 success=prim['difference']>=.01 and prim['ci95'][0]>0 and secondary['difference']>0 and sum(v>0 for v in seed_diffs.values())>=2
 masks={'z_0p02_0p04':(df.z>=.02)&(df.z<.04),'z_0p04_0p06':(df.z>=.04)&(df.z<.06),'petro_snr_ge10':df.petro_snr>=10,'fiber_0p2_1':df.fiber_fraction_r.between(.2,1),'one_neighbor':df.n_neighbors==1,'multiple_neighbors':df.n_neighbors>1}
 sub={}
 for name,keep in masks.items():
  f=df.loc[keep];valid=len(f)>=50 and f.component_id.nunique()>=30
  sub[name]={'n':len(f),'components':int(f.component_id.nunique()),'eligible_for_comparison':valid,
   'metrics':{col:metrics(f.observed_log_sfr.to_numpy(),f[col].to_numpy()) for col in ['ridge_C1','ridge_C2','ridge_C3','mlp_C1','mlp_C2','mlp_C3']} if valid else None}
 features=pd.read_parquet(ROOT/'data/coupling_features.parquet');dev=features.loc[features.split!='test','log_tide_analytic'];cuts=np.quantile(dev,[.25,.5,.75])
 bins=np.digitize(df.log_tide_analytic,cuts);qbins=[]
 for b in range(4):
  f=df.loc[bins==b];row={'quartile':b+1,'n':len(f),'median_log_Q':float(f.log_tide_analytic.median()),'residuals':{}}
  for col in ['ridge_B','ridge_C1','ridge_C3']:
   e=f[col]-f.observed_log_sfr;row['residuals'][col]={'median':float(e.median()),'p16':float(e.quantile(.16)),'p84':float(e.quantile(.84))}
  qbins.append(row)
 result={'status':'evaluated frozen models without new training','study':'post-primary exploratory internal grouped test','n_test':len(df),'test_components':ng,'test_plates':nplates,
 'predictions_sha256':digest(ROOT/'results/test_predictions.csv'),'component_bootstrap':{'replicates':1000,'seed':20261005,'unit':'whole connected components sampled uniformly with replacement; metrics weight objects'},
 'comparisons':comparisons,'plate_bootstrap':{'replicates':500,'seed':20261007,'comparisons':plate} if plate else None,
 'primary_success':bool(success),'primary_threshold_mae_dex':.01,'mlp_individual_seed_C1_minus_C2_mae_dex':seed_diffs,
 'subsets':sub,'Q_quartile_dev_cutpoints':cuts.tolist(),'Q_test_residual_bins':qbins,
 'all_model_files_still_match_frozen_hashes':True}
 save_json(ROOT/'results/coupling_evaluation.json',result)
 print(json.dumps({k:result[k] for k in ['n_test','test_components','test_plates','comparisons','primary_success','mlp_individual_seed_C1_minus_C2_mae_dex']},indent=2))
if __name__=='__main__':main()
