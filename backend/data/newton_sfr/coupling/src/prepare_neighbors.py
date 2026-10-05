"""Construct observed projected-neighbour data without inspecting SFR outcomes.

This is a post-primary exploratory extension. Original inputs are read-only.
"""
from pathlib import Path
import hashlib,json,time
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from astropy.cosmology import FlatLambdaCDM
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT.parent/'sdss-sfr-project'
COSMO=FlatLambdaCDM(H0=70,Om0=.3,Tcmb0=0)
C=299792.458
MLO,MHI=np.log10(2.5e9),np.log10(4e10)

def digest(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()

def xyz(ra,dec):
 a,d=np.deg2rad(ra),np.deg2rad(dec)
 return np.column_stack((np.cos(d)*np.cos(a),np.cos(d)*np.sin(a),np.sin(d)))

def main():
 started=time.time();(ROOT/'data').mkdir(exist_ok=True);(ROOT/'results').mkdir(exist_ok=True)
 columns=['objID','specObjID','survey','ra','dec','z','zErr','zWarning','sciencePrimary',
 'mpajhu_reliable','mpajhu_z_warning','mpajhu_primtarget','clean','mode','type',
 'lgm_tot_p50','lgm_tot_p16','lgm_tot_p84','petroR50_r','petroR90_r',
 'petroFlux_r','petroFluxIvar_r','extinction_r','spectral_sn_median','plate']
 # SFR is deliberately not read here.
 raw=pd.read_csv(BASE/'data/raw/catalogue.csv.gz',usecols=columns,dtype={'objID':str,'specObjID':str})
 for c in columns:
  if c not in ['objID','specObjID','survey']:raw[c]=pd.to_numeric(raw[c],errors='coerce')
 selections=[]
 def select(frame,name,keep):
  out=frame.loc[keep].copy();selections.append({'table':name,'before':len(frame),'kept':len(out)});return out
 valid=(raw.survey.str.lower()=='sdss')&(raw.sciencePrimary==1)&(raw.zWarning==0)&(raw.mpajhu_reliable==1)&(raw.mpajhu_z_warning==0)&raw.z.between(.005,.15,inclusive='left')
 d=select(raw,'neighbor_reliable_primary_spectrum',valid)
 d=select(d,'neighbor_main_target_clean_photo',((d.mpajhu_primtarget.fillna(0).astype('int64')&64)!=0)&(d.clean==1)&(d['mode']==1)&(d['type']==3))
 d=select(d,'neighbor_mass_in_original_network_domain',d.lgm_tot_p50.between(MLO,MHI)&np.isfinite(d.lgm_tot_p16)&np.isfinite(d.lgm_tot_p84)&(d.lgm_tot_p16>-90)&(d.lgm_tot_p84<90)&(d.lgm_tot_p16<=d.lgm_tot_p50)&(d.lgm_tot_p50<=d.lgm_tot_p84))
 d['petro_snr']=d.petroFlux_r*np.sqrt(d.petroFluxIvar_r.where(d.petroFluxIvar_r>0))
 d['r0']=22.5-2.5*np.log10(d.petroFlux_r.where(d.petroFlux_r>0))-d.extinction_r
 d=select(d,'neighbor_flux_limit_and_snr5',np.isfinite(d.r0)&(d.r0<=17.77)&(d.petro_snr>=5))
 before=len(d);d=d.sort_values(['objID','spectral_sn_median','specObjID'],ascending=[True,False,True]).drop_duplicates('objID').reset_index(drop=True)
 selections.append({'table':'neighbor_one_spectrum_per_object','before':before,'kept':len(d)})
 hostcols=['objID','specObjID','survey','ra','dec','z','plate','Mr','lgm_tot_p50','lgm_tot_p16','lgm_tot_p84','petroR50_r','petroR90_r','petroFlux_r','petroFluxIvar_r','fiber_fraction_r','gr0']
 host=pd.read_parquet(BASE/'data/processed/main_sample.parquet',columns=hostcols)
 host['petro_snr']=host.petroFlux_r*np.sqrt(host.petroFluxIvar_r)
 host=select(host,'host_sdss_redshift_0p02_0p06_mass_domain',(host.survey.str.lower()=='sdss')&host.z.between(.02,.06,inclusive='left')&host.lgm_tot_p50.between(MLO,MHI))
 host=select(host,'host_measurement_quality',np.isfinite(host.petroR50_r)&(host.petroR50_r>0)&(host.petroR50_r<1000)&np.isfinite(host.petroR90_r)&(host.petroR90_r>=host.petroR50_r)&(host.petro_snr>=5)&np.isfinite(host.fiber_fraction_r)&(host.fiber_fraction_r>0)&np.isfinite(host.Mr)&np.isfinite(host.lgm_tot_p16)&np.isfinite(host.lgm_tot_p84)&(host.lgm_tot_p16>-90)&(host.lgm_tot_p84<90)&(host.lgm_tot_p16<=host.lgm_tot_p50)&(host.lgm_tot_p50<=host.lgm_tot_p84))
 host=host.sort_values('objID').reset_index(drop=True)
 host['radius_kpc']=COSMO.angular_diameter_distance(host.z.to_numpy()).value*1000*np.deg2rad(host.petroR50_r.to_numpy()/3600)
 host['mass_solar']=10**host.lgm_tot_p50.to_numpy()
 d['mass_solar']=10**d.lgm_tot_p50.to_numpy()
 # Oversearch by 0.005 in redshift, larger than the permitted dv500 shift.
 maxangle=150/(COSMO.angular_diameter_distance(host.z.to_numpy()-.005).value*1000)
 ni=cKDTree(xyz(d.ra,d.dec)).query_ball_point(xyz(host.ra,host.dec),2*np.sin(maxangle/2),return_sorted=True)
 counts=np.array([len(x) for x in ni]);hi=np.repeat(np.arange(len(host)),counts);ji=np.concatenate(ni).astype(int)
 a=host.iloc[hi];b=d.iloc[ji]
 delta=np.deg2rad(b.ra.to_numpy()-a.ra.to_numpy());da=np.deg2rad(a.dec.to_numpy());db=np.deg2rad(b.dec.to_numpy())
 east=np.cos(db)*np.sin(delta);north=np.cos(da)*np.sin(db)-np.sin(da)*np.cos(db)*np.cos(delta)
 sintheta=np.hypot(east,north);costheta=np.sin(da)*np.sin(db)+np.cos(da)*np.cos(db)*np.cos(delta)
 angle=np.arctan2(sintheta,costheta);zmean=.5*(a.z.to_numpy()+b.z.to_numpy())
 rp=angle*COSMO.angular_diameter_distance(zmean).value*1000
 dv=C*np.abs(a.z.to_numpy()-b.z.to_numpy())/(1+zmean)
 massratio=b.mass_solar.to_numpy()/a.mass_solar.to_numpy()
 ok=(a.objID.to_numpy()!=b.objID.to_numpy())&(rp>0)&(rp<=150)&(dv<=500)
 pairs=pd.DataFrame({'target_id':a.objID.to_numpy()[ok],'neighbor_id':b.objID.to_numpy()[ok],
 'target_row':hi[ok],'neighbor_row':ji[ok],'projected_sep_kpc':rp[ok],'theta_arcsec':np.rad2deg(angle[ok])*3600,
 'delta_v_kms':dv[ok],'mass_ratio':massratio[ok],'mass_target_solar':a.mass_solar.to_numpy()[ok],
 'mass_neighbor_solar':b.mass_solar.to_numpy()[ok],'radius_target_kpc':a.radius_kpc.to_numpy()[ok],
 'east_unit':east[ok]/sintheta[ok],'north_unit':north[ok]/sintheta[ok],
 'z_target':a.z.to_numpy()[ok],'z_neighbor':b.z.to_numpy()[ok]})
 pairs['in_pair_science_range']=(pairs.projected_sep_kpc>=10)&pairs.mass_ratio.between(.1,10)
 pairs['primary_angular_cut']=pairs.in_pair_science_range&(pairs.theta_arcsec>=55)
 pairs['target_radius_over_separation']=pairs.radius_target_kpc/pairs.projected_sep_kpc
 assert not pairs[['target_id','neighbor_id']].duplicated().any()
 # Full graph includes tracer-tracer edges, even if neither endpoint is SF.
 nodes=pd.concat([d[['objID','ra','dec','z']],host[['objID','ra','dec','z']]],ignore_index=True).drop_duplicates('objID')
 nodes=nodes.iloc[sorted(range(len(nodes)),key=lambda i:int(nodes.objID.iloc[i]))].reset_index(drop=True)
 ids=nodes.objID.tolist();pos={v:i for i,v in enumerate(ids)};parent=np.arange(len(ids))
 def find(i):
  while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
  return i
 tree=cKDTree(xyz(nodes.ra,nodes.dec))
 maxa=150/(COSMO.angular_diameter_distance(np.maximum(.005,nodes.z.to_numpy()-.002)).value*1000)
 adj=tree.query_ball_point(xyz(nodes.ra,nodes.dec),2*np.sin(maxa/2),return_sorted=True)
 ii=np.repeat(np.arange(len(nodes)),[len(v) for v in adj]);jj=np.concatenate(adj).astype(int)
 distinct=ii<jj;ii,jj=ii[distinct],jj[distinct]
 va=xyz(nodes.ra,nodes.dec)[ii];vb=xyz(nodes.ra,nodes.dec)[jj]
 ga=np.arctan2(np.linalg.norm(np.cross(va,vb),axis=1),np.sum(va*vb,axis=1))
 gz=.5*(nodes.z.to_numpy()[ii]+nodes.z.to_numpy()[jj])
 gr=ga*COSMO.angular_diameter_distance(gz).value*1000
 gv=C*np.abs(nodes.z.to_numpy()[ii]-nodes.z.to_numpy()[jj])/(1+gz)
 keep=(gr>0)&(gr<=150)&(gv<=500)
 graph_pairs=np.column_stack([ii[keep],jj[keep]])
 angular_pairs=tree.query_pairs(2*np.sin(np.deg2rad(1/3600)/2),output_type='ndarray')
 union_pairs=np.unique(np.concatenate([graph_pairs,angular_pairs]),axis=0)
 for i,j in union_pairs:
  i,j=find(i),find(j);parent[max(i,j)]=min(i,j)
 graph=pd.DataFrame({'node_a':[ids[i] for i in union_pairs[:,0]],'node_b':[ids[j] for j in union_pairs[:,1]]})
 graph.to_parquet(ROOT/'data/group_graph_edges.parquet',index=False)
 groups={s:ids[find(i)] for s,i in pos.items()}
 host['component_id']=host.objID.map(groups)
 d['component_id']=d.objID.map(groups)
 salt='NEWTON-SFR-COUPLING:20261004:v1:'
 u=host.component_id.map(lambda s:int.from_bytes(hashlib.sha256((salt+s).encode()).digest()[:8],'big')/2**64)
 host['split']=np.where(u<.70,'train',np.where(u<.85,'validation','test'))
 pairs['component_id']=pairs.target_id.map(groups)
 pairs['split']=pairs.target_id.map(host.set_index('objID').split)
 assert all(groups[t]==groups[n] for t,n in zip(pairs.target_id,pairs.neighbor_id))
 host['n_candidate_neighbors']=host.objID.map(pairs.groupby('target_id').size()).fillna(0).astype(int)
 host['n_primary_neighbors']=host.objID.map(pairs.loc[pairs.primary_angular_cut].groupby('target_id').size()).fillna(0).astype(int)
 primary=host.loc[host.n_primary_neighbors>0]
 # Single-pair geometry and masses, never outcomes.
 host.to_parquet(ROOT/'data/eligible_hosts.parquet',index=False)
 d.to_parquet(ROOT/'data/neighbor_tracers.parquet',index=False)
 pairs.to_parquet(ROOT/'data/candidate_pairs.parquet',index=False)
 host[['objID','component_id','split','n_candidate_neighbors','n_primary_neighbors']].to_csv(ROOT/'data/group_split.csv',index=False)
 result={'status':'neighbors_prepared_without_sfr_outcomes','sources':{'raw_sha256':digest(BASE/'data/raw/catalogue.csv.gz'),'primary_sample_sha256':digest(BASE/'data/processed/main_sample.parquet')},
 'selection':selections,'eligible_hosts':len(host),'tracer_neighbors':len(d),'angular_search_candidate_links':len(hi),
 'full_graph_nodes':len(nodes),'full_graph_edges':len(graph),'one_arcsec_group_pairs':len(angular_pairs),'group_envelope_directed_pairs':len(pairs),'science_range_directed_pairs':int(pairs.in_pair_science_range.sum()),'primary_theta_ge55_directed_pairs':int(pairs.primary_angular_cut.sum()),
 'hosts_with_any_candidate':int((host.n_candidate_neighbors>0).sum()),'primary_hosts':len(primary),
 'primary_splits':primary.split.value_counts().to_dict(),'primary_components':int(primary.component_id.nunique()),
 'largest_primary_component':int(primary.groupby('component_id').size().max()) if len(primary) else 0,
 'all_pairs_cross_split_edges':0,'split_salt':salt,'geometry':{'rp':'theta * DA(mean pair redshift), physical kpc','dv':'c abs(dz)/(1+mean z)','rproj_kpc':[10,150],'dv_max_kms':500,'mass_solar':[2.5e9,4e10],'mass_ratio':[.1,10],'theta_primary_min_arcsec':55,'target_z':[.02,.06], 'survey':'sdss','group_envelope':'all observed pairs within150kpc/dv500, regardless of science lower-distance, angular or mass-ratio thresholds','sfr_never_loaded':True},
 'primary_radius_over_r_quantiles':np.quantile(pairs.loc[pairs.primary_angular_cut,'target_radius_over_separation'],[0,.5,.95,1]).tolist() if len(primary) else [],
 'outputs_sha256':{str(p.relative_to(ROOT)):digest(p) for p in (ROOT/'data').glob('*.parquet')},'elapsed_seconds':time.time()-started}
 (ROOT/'results/neighbor_preparation.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
 print(json.dumps(result,indent=2))
if __name__=='__main__':main()
