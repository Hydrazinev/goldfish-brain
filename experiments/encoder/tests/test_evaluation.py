import numpy as np
import pytest

from evaluate import metrics,paired_bootstrap,predictions,wilson


def test_unknown_false_acceptance_and_correct_name_metrics_are_distinct():
    rows=[{'unknown':False,'correct_top1':True,'accepted':True},
          {'unknown':False,'correct_top1':False,'accepted':True},
          {'unknown':True,'correct_top1':False,'accepted':True},
          {'unknown':True,'correct_top1':False,'accepted':False}]
    m=metrics(rows)
    assert m['known_top1_accuracy']==.5 and m['accepted_name_precision']==pytest.approx(1/3)
    assert m['unknown_false_accept_rate']==.5 and m['wrong_names_accepted']==2
    assert wilson(0,12)[1]>.2  # Zero observed false accepts is not zero risk.


def test_candidate_and_baseline_bootstrap_pairs_whole_episodes():
    rows=[{'group':g,'unknown':False,'correct_top1':True,'accepted':True,'frame_id':g}
          for g in ['S1E1','S1E2','S1E3']]
    result=paired_bootstrap(rows,rows,repetitions=20)
    assert result['clusters']==3
    assert all(v==[0.,0.] for v in result['candidate_minus_baseline_95_percentile_intervals'].values())


def test_enrollment_gallery_scoped_to_frame_and_threshold_fixed():
    refs=[{'actor_id':'a'},{'actor_id':'b'}]
    queries=[{'actor_id':'a','gallery_actors':['a'],'frame_id':'1','group':'e'},
             {'actor_id':None,'gallery_actors':['b'],'frame_id':'2','group':'e'}]
    result=predictions(refs,queries,np.eye(2),np.array([[1.,0.],[1.,0.]]))
    assert result[0]['correct_top1'] and result[0]['accepted']
    assert result[1]['unknown'] and not result[1]['accepted']
