"""Protocol-fixed training, validation selection, freeze, then internal test scoring.

Labels were historically used by the earlier study: this is an exploratory
extension. No SFR gradient enters the frozen NewtonNet module.
"""
from pathlib import Path
import json,hashlib,copy,time,platform
from datetime import datetime,timezone
import numpy as np
import pandas as pd
import torch
from prepare_features import FEATURES
ROOT=Path(__file__).resolve().parents[1]
SEEDS=[6173,14973,27183]
ALPHAS=[.1,1.,10.,100.]

def digest(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def save_json(path,x):Path(path).write_text(json.dumps(x,indent=2,allow_nan=False)+'\n')
def utc():return datetime.now(timezone.utc).isoformat()
def metrics(y,p):
 e=p-y
 return {'n':len(y),'mae_dex':float(np.abs(e).mean()),'rmse_dex':float(np.sqrt(np.mean(e**2))),
 'r2':float(1-np.sum(e**2)/np.sum((y-y.mean())**2)),
 'median_bias_dex':float(np.median(e)),'residual_p16_dex':float(np.quantile(e,.16)),'residual_p84_dex':float(np.quantile(e,.84))}
def expand(z):
 return np.column_stack([z]+[z[:,i]*z[:,j] for i in range(z.shape[1]) for j in range(i,z.shape[1])])
def ridge_fit(x,y,alpha):
 xm=x.mean(0);xs=x.std(0);xs=np.where(xs>1e-12,xs,1.)
 v=expand((x-xm)/xs);vm=v.mean(0);vs=v.std(0);keep=vs>1e-12
 w=(v[:,keep]-vm[keep])/vs[keep];ym=float(y.mean());ys=float(y.std())
 design=np.column_stack([np.ones(len(w)),w]);penalty=np.eye(design.shape[1])*alpha;penalty[0,0]=0
 coef=np.linalg.solve(design.T@design+penalty,design.T@((y-ym)/ys))
 return {'x_mean':xm.tolist(),'x_scale':xs.tolist(),'poly_mean':vm.tolist(),'poly_scale':vs.tolist(),'poly_keep':keep.tolist(),
 'y_mean':ym,'y_scale':ys,'coefficients':coef.tolist(),'alpha':alpha,'n_train':len(y),'sum_squared_objective':True,'unpenalized_intercept':True}
def ridge_predict(model,x):
 v=expand((x-np.array(model['x_mean']))/np.array(model['x_scale']));keep=np.array(model['poly_keep'])
 v=(v[:,keep]-np.array(model['poly_mean'])[keep])/np.array(model['poly_scale'])[keep]
 return (np.column_stack([np.ones(len(v)),v])@np.array(model['coefficients']))*model['y_scale']+model['y_mean']
def make_mlp(d):return torch.nn.Sequential(torch.nn.Linear(d,16),torch.nn.Tanh(),torch.nn.Linear(16,16),torch.nn.Tanh(),torch.nn.Linear(16,1)).double()
def mlp_fit(x,y,xv,yv,seed):
 torch.manual_seed(seed)
 model=make_mlp(x.shape[1]);xm=x.mean(0);xs=x.std(0);xs=np.where(xs>1e-12,xs,1.);ym=float(y.mean());ys=float(y.std())
 xx=torch.tensor((x-xm)/xs,dtype=torch.float64);yy=torch.tensor((y-ym)/ys,dtype=torch.float64).reshape(-1,1)
 vx=torch.tensor((xv-xm)/xs,dtype=torch.float64)
 optimizer=torch.optim.Adam(model.parameters(),lr=.001,weight_decay=.001)
 generator=torch.Generator().manual_seed(seed+1)
 best=float('inf');best_epoch=0;best_state=None;bad=0;history=[]
 for epoch in range(1,301):
  model.train();order=torch.randperm(len(xx),generator=generator)
  for start in range(0,len(xx),256):
   ix=order[start:start+256];optimizer.zero_grad();loss=((model(xx[ix])-yy[ix])**2).mean();loss.backward();optimizer.step()
  model.eval()
  with torch.no_grad():
   yp=model(vx).numpy().ravel()*ys+ym;val=float(np.abs(yp-yv).mean());train_loss=float(((model(xx)-yy)**2).mean())
  history.append({'epoch':epoch,'train_standardized_mse':train_loss,'validation_mae_dex':val})
  if val<best-1e-7:best=val;best_epoch=epoch;best_state=copy.deepcopy(model.state_dict());bad=0
  else:bad+=1
  if bad>=30:break
 model.load_state_dict(best_state)
 return model,{'seed':seed,'x_mean':xm.tolist(),'x_scale':xs.tolist(),'y_mean':ym,'y_scale':ys,'best_epoch':best_epoch,'epochs_run':epoch,
 'validation_mae_dex':best,'hidden':[16,16],'activation':'tanh','learning_rate':.001,'weight_decay':.001,'batch_size':256,
 'max_epochs':300,'patience':30,'min_validation_improvement_dex':1e-7,'dtype':'float64','history':history}
def mlp_predict(model,config,x):
 xx=torch.tensor((x-np.array(config['x_mean']))/np.array(config['x_scale']),dtype=torch.float64)
 model.eval()
 with torch.no_grad():return model(xx).numpy().ravel()*config['y_scale']+config['y_mean']

def main():
 if (ROOT/'models/FROZEN.json').exists():raise RuntimeError('Frozen results exist: preserve them; do not retrain silently.')
 start=time.time();torch.set_num_threads(1);torch.use_deterministic_algorithms(True)
 protocol=json.loads((ROOT/'docs/PROTOCOL_FROZEN.json').read_text())
 for p,h in protocol['sha256'].items():assert digest(ROOT/p)==h,(p,'changed after protocol freeze')
 verify=json.loads((ROOT/'results/coupling_data_verification.json').read_text())
 assert verify['status']=='passed'
 # First new-experiment label read occurs only after the frozen protocol and QC gates.
 labels=pd.read_parquet(ROOT.parent/'sdss-sfr-project/data/processed/main_sample.parquet',columns=['objID','sfr_tot_p50'])
 frame=pd.read_parquet(ROOT/'data/coupling_features.parquet').merge(labels,on='objID',validate='one_to_one')
 assert len(frame)==2003 and np.isfinite(frame.sfr_tot_p50).all()
 train=frame.loc[frame.split=='train'].copy();val=frame.loc[frame.split=='validation'].copy();test=frame.loc[frame.split=='test'].copy()
 assert len(train)>=500 and len(val)>=100 and len(test)>=100 and test.component_id.nunique()>=50
 frame[['objID','component_id','split','sfr_tot_p50']].to_csv(ROOT/'data/training_labels_and_split.csv',index=False)
 y=train.sfr_tot_p50.to_numpy();yv=val.sfr_tot_p50.to_numpy()
 ridge={};mlps={};selection={};paths=[]
 print(f'Training {len(train)}; validation {len(val)}; reserved test {len(test)}',flush=True)
 for group,cols in FEATURES.items():
  x=train[cols].to_numpy();xv=val[cols].to_numpy();candidates=[]
  for alpha in ALPHAS:
   model=ridge_fit(x,y,alpha);pred=ridge_predict(model,xv);score=float(np.abs(pred-yv).mean())
   model.update({'feature_group':group,'features':cols,'validation_mae_dex':score})
   path=ROOT/f'models/ridge_{group}_alpha{alpha:g}.json';save_json(path,model);paths.append(path)
   candidates.append((score,-alpha,model))
  ridge[group]=min(candidates,key=lambda t:(t[0],t[1]))[2]
  selection[group]={'ridge_alpha':ridge[group]['alpha'],'ridge_validation_mae_dex':ridge[group]['validation_mae_dex']}
  print(f'{group} ridge alpha={ridge[group]["alpha"]} valMAE={ridge[group]["validation_mae_dex"]:.6f}',flush=True)
  if group=='B':continue
  mlps[group]=[]
  for seed in SEEDS:
   model,config=mlp_fit(x,y,xv,yv,seed);config.update({'feature_group':group,'features':cols})
   path=ROOT/f'models/mlp_{group}_seed{seed}.pt';torch.save({'state_dict':model.state_dict(),'config':config},path);paths.append(path)
   hp=ROOT/f'models/mlp_{group}_seed{seed}.json';save_json(hp,config);paths.append(hp)
   mlps[group].append((model,config))
   print(f'{group} MLP seed={seed} epoch={config["best_epoch"]} valMAE={config["validation_mae_dex"]:.6f}',flush=True)
  selection[group]['mlp_validation_mae_dex']=float(np.abs(np.mean([mlp_predict(m,c,xv) for m,c in mlps[group]],axis=0)-yv).mean())
 save_json(ROOT/'results/validation_selection.json',selection);paths.append(ROOT/'results/validation_selection.json')
 freeze={'frozen_at_utc':utc(),'status':'all_selection_complete_before_test_prediction','study':'post-primary exploratory; historical labels already exposed',
 'protocol_freeze_sha256':digest(ROOT/'docs/PROTOCOL_FROZEN.json'),'inputs_sha256':{str(p.relative_to(ROOT)):digest(p) for p in [ROOT/'data/coupling_features.parquet',ROOT/'data/training_labels_and_split.csv',ROOT/'results/coupling_data_verification.json']},
 'source_sha256':{f'src/{name}':digest(ROOT/'src'/name) for name in ['train_coupled_models.py','prepare_features.py','prepare_neighbors.py','newton_bridge.py']},
 'model_sha256':{str(p.relative_to(ROOT)):digest(p) for p in paths},'feature_groups':FEATURES,'seeds':SEEDS,'alphas':ALPHAS,'selection':selection,
 'counts':{'train':len(train),'validation':len(val),'test':len(test),'test_components':int(test.component_id.nunique())},
 'runtime':{'python':platform.python_version(),'numpy':np.__version__,'pandas':pd.__version__,'torch':torch.__version__},
 'newtonnet_sfr_gradient':False,'test_metrics_used_for_selection':False}
 save_json(ROOT/'models/FROZEN.json',freeze)
 print('All models FROZEN; now scoring internal grouped test.',flush=True)
 yt=test.sfr_tot_p50.to_numpy();preds=test[['objID','component_id','split','plate','z','Mr','petro_snr','fiber_fraction_r','n_neighbors','log_tide_analytic','log_tide_newtonnet']].copy();preds['observed_log_sfr']=yt
 scores={}
 for group,cols in FEATURES.items():
  x=test[cols].to_numpy();p=ridge_predict(ridge[group],x);name=f'ridge_{group}';preds[name]=p;scores[name]=metrics(yt,p)
  if group in mlps:
   pp=[]
   for model,config in mlps[group]:
    p=mlp_predict(model,config,x);name=f'mlp_{group}_seed{config["seed"]}';preds[name]=p;scores[name]=metrics(yt,p);pp.append(p)
   p=np.mean(pp,axis=0);name=f'mlp_{group}';preds[name]=p;scores[name]=metrics(yt,p)
 preds.to_csv(ROOT/'results/test_predictions.csv',index=False)
 result={'status':'test_scored_after_freeze','scored_at_utc':utc(),'freeze_sha256':digest(ROOT/'models/FROZEN.json'),'predictions_sha256':digest(ROOT/'results/test_predictions.csv'),
 'study':'post-primary exploratory internal grouped test','counts':freeze['counts'],'metrics':scores,
 'analytic_newton_prediction_max_abs_diff_dex':{'ridge':float(np.max(np.abs(preds.ridge_C2-preds.ridge_C3))),'mlp_ensemble':float(np.max(np.abs(preds.mlp_C2-preds.mlp_C3)))},
 'elapsed_seconds':time.time()-start}
 save_json(ROOT/'results/model_metrics.json',result)
 print(json.dumps(result,indent=2),flush=True)
if __name__=='__main__':main()
