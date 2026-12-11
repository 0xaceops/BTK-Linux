from copy import deepcopy
from unittest.mock import patch
from backend.ai_engine import match


class Vector:
    def __init__(self,values): self.values=values
    def __matmul__(self,other): return sum(a*b for a,b in zip(self.values,other.values))


class LocalModel:
    def encode(self,texts,normalize_embeddings):
        assert normalize_embeddings
        return [Vector([1,0]),Vector([.8,.6]),Vector([.4,.916515])][:len(texts)]


def test_local_matches_have_individual_scores_and_skill_evidence_without_mutating_jobs():
    jobs=[{'id':1,'title':'Python Engineer','description':'Build services','skills':['Python','SQL']},
          {'id':2,'title':'Support','description':'Support users','skills':['Excel']}]
    original=deepcopy(jobs)
    with patch('backend.ai_engine._model',LocalModel()): result=match('Python Linux',jobs)
    assert result['engine']=='local_embedding'
    # Embedding similarity is not a calibrated hiring/skill-coverage score.
    assert result['score']==50 and result['jobs_compared']==2
    assert [job['match_score'] for job in result['matched_jobs']]==[50]
    assert result['matched_jobs'][0]['semantic_similarity']==80
    assert result['matched_jobs'][0]['matched_skills']==['Python']
    assert result['matched_jobs'][0]['missing_skills']==['SQL']
    assert jobs==original


def test_local_keyword_fallback_reports_actual_method_and_supports_empty_results():
    class BrokenModel:
        def encode(self,*args,**kwargs): raise RuntimeError('model unavailable')
    with patch('backend.ai_engine._model',BrokenModel()):
        result=match('Python Linux',[{'title':'Python','description':'Linux','skills':['Python']}])
        empty=match('Python Linux',[])
    assert result['engine']=='local_evidence'
    assert result['matched_jobs'][0]['match_score']==result['score']
    assert empty['score'] is None and empty['matched_jobs']==[] and empty['jobs_compared']==0
