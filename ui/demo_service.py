"""UI demo only. Replace these functions with modules A–D during integration."""
QUESTIONS = [
    ('battery', '你希望手機充一次電，就能陪你一整天嗎？', '例如長時間外出、通勤或追劇。'),
    ('gaming', '你會用手機玩需要高效能的遊戲嗎？', '例如大型 3D 遊戲或高畫質遊戲。'),
    ('camera', '你很在意拍照和錄影的品質嗎？', '例如旅行、人物或夜景攝影。'),
    ('light', '你偏好輕巧、容易單手握持的手機嗎？', '例如長時間閱讀或隨身攜帶。'),
]
OPTIONS = [('是', 1), ('或許是', .5), ('不知道', 0), ('或許不是', -.5), ('否', -1)]
TAGS = {'長續航':'battery','遊戲效能':'gaming','拍照錄影':'camera','輕薄好握':'light'}
MODELS = [
 {'name':'Aurora X','type':'效能型','battery':4,'gaming':5,'camera':3,'light':2,'price':23900},
 {'name':'Luna Pro','type':'影像型','battery':3,'gaming':4,'camera':5,'light':3,'price':26900},
 {'name':'Nimbus Air','type':'輕巧型','battery':3,'gaming':2,'camera':3,'light':5,'price':15900},
 {'name':'Solace Max','type':'續航型','battery':5,'gaming':3,'camera':3,'light':2,'price':18900},
]
def rank(answers, tags):
    weights = dict(answers)
    for t in tags:
        if t in TAGS: weights[TAGS[t]] = weights.get(TAGS[t],0) + 1
    return sorted(MODELS,key=lambda m:sum(weights.get(k,0)*(m[k]-3) for k in TAGS.values()),reverse=True)
