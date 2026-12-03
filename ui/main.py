from pathlib import Path
import base64
import re
import sqlite3
from contextlib import closing
from uuid import uuid4
from profile_service import ProfileService, personalized_result, save_current_session, record_phone_action
from dataclasses import replace
from types import SimpleNamespace
from html import escape
import streamlit as st
from demo_service import TAGS, rank

from question_config import (
    QUESTIONS,
    FEATURES,
    IMPORTANCE
)

from integration_service import (
    get_phones,
    get_brands,
    create_state,
    make_signal,
    build_state,
    get_recommendations
    
)

from integration_service import (
    create_manager,
    parse_wish,
    get_next_question,
    apply_option,
    complete_state,
    get_explanation
)


ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title='NOAH｜手機推薦精靈', page_icon='✦', layout='wide')
st.html(ROOT / 'style.css')
st.html("""<style>
/* 問答頁的五個選項皆可觸發思考表情 */
body:has(:is(.st-key-yes,.st-key-no,.st-key-answer_important,.st-key-answer_unknown,.st-key-answer_slight) button:hover) .noah-quiz-expression .noah-normal {opacity:0;}
body:has(:is(.st-key-yes,.st-key-no,.st-key-answer_important,.st-key-answer_unknown,.st-key-answer_slight) button:hover) .noah-quiz-expression .noah-thinking2 {opacity:1;}
.noah-quiz-expression {animation:expressionFloat 3s ease-in-out infinite;}
.noah-quiz-expression .noah-thinking2 {position:absolute;inset:0;height:100%;object-fit:contain;}
@media(prefers-reduced-motion:reduce){.noah-quiz-expression{animation:none!important}}
</style>""")
S = st.session_state
for k,v in {'page':'home','answers':{},'q':0,'tags':[],'need':'','liked':{},'user_id':None,'account_selected':False,'session_id':uuid4().hex}.items():
    if k not in S: S[k]=v

def go(page): S.page=page


def next_extra_feature(state):
    # 使用 C 模組的選題規則；跳過的項目僅在選題用副本中標記。
    probe = state
    skipped = S.get('extra_skipped', [])
    for feature in skipped:
        option = SimpleNamespace(weight=None, confidence=0.0,
                                 status='uncertain', confirmed=False)
        probe = apply_option(probe, feature, option)
    if state.interaction_mode == 'structured' and 'manager' not in S:
        # 純選項模式不必啟動 LLM；尚未回答的題目仍可補答。
        return next((k for k, _, _ in QUESTIONS if k not in probe.preferences), None)
    return S.manager.pick_next_feature(probe)


def refresh_extra_tags():
    S.ai_tags = [FEATURES.get(k, k) for k, v in S.state.preferences.items()
                 if v.status == 'known' and v.weight is not None and v.weight > 0]


def advance_extra():
    S.extra_feature = next_extra_feature(S.state)
    S.page = 'extra_quiz' if S.extra_feature is not None else 'ai_review'


def submit_wish():

    # 取得使用者輸入
    text = S.get("need_widget", S.need).strip()

    # 加入使用者選擇的需求標籤
    tags = S.get("tag_widget", S.tags)

    if tags:
        text += "\n我重視：" + "、".join(tags)

    if not text.strip():
        S.ai_error = "請先輸入需求或選擇需求標籤。"
        return

    S.extra_skipped = []
    S.extra_history = []
    S.ai_text = text
    S.ai_error = ""
    S.page = "ai_loading"


def answer_ai(option):

    q = S.ai_question

    S.state = apply_option(
        S.state,
        q.feature,
        option
    )

    S.page = "ai_review"


def submit_ai_answer():

    text = S.get("ai_answer_widget", "").strip()

    if not text:
        S.ai_answer_error = "請先輸入你的想法。"
        return

    S.ai_answer_text = text
    S.ai_answer_error = ""

    S.page = "ai_answer_loading"


def reset():
    for k in ('answers','q','tags','need','liked','need_widget','tag_widget','ai_question',
'ai_tags',
'ai_text',
'ai_error',
'ai_allow_unverified',
'manager',
'state',
'result','ai_answer_widget',
'ai_answer_text',
'ai_answer_error','structured_constraints','extra_questions','extra_q','extra_skipped','extra_history','extra_feature','result_selection','result_signature','saved_intake','feedback_events','supplement_text','profile_return','memory_mode','memory_choice'):
        S.pop(k,None)
    S.session_id = uuid4().hex
    S.page='home'

def start_quiz():
    S.q = 0
    S.answers = {}
    S.extra_skipped = []
    S.extra_history = []
    S.pop('state', None)
    S.pop('manager', None)
    S.page = 'quiz_intro'

def answer(value):

    feature = QUESTIONS[S.q][0]

    S.answers = {
        **S.answers,
        feature: value
    }

    S.q += 1

    if S.q >= len(QUESTIONS):
        finish_quiz()

def finish_quiz():
    S.state = replace(build_state(S.answers, mode='structured'), intake_complete=False)
    refresh_extra_tags()
    S.page = 'ai_review'

def previous_review():
    S.q = max(0, min(S.q, len(QUESTIONS) - 1))
    S.page = 'quiz'

def previous():
    if S.q>0:
        S.q-=1
        S.answers={k:v for k,v in S.answers.items() if k!=QUESTIONS[S.q][0]}
    else: S.page='quiz_intro'

@st.cache_data
def img_data(name):
    return 'data:image/png;base64,'+base64.b64encode((ROOT/'assets'/name).read_bytes()).decode()

def html(s): st.html(s)

def portrait(name='noah-front.png',small=False):
    html(f'<div class="portrait {"small" if small else ""}"><img alt="諾亞" src="{img_data(name)}"></div>')

def expression_portrait():
    html(f'''<div class="noah-expression noah-quiz-expression">
        <img class="noah-normal" alt="諾亞" src="{img_data('noah-front.png')}">
        <img class="noah-thinking2" alt="" src="{img_data('noah-thinking2.png')}">
    </div>''')


def progress(n):
    html('<div class="progressline">'+''.join('<span class="on"></span>' if i<n else '<span></span>' for i in range(5))+'</div>')

def question(title,hint):
    html(f'<div class="question">{title}</div><div class="qhint">{hint}</div>')

def button(label, key, callback, args=(), primary=False):
    st.button(label,key=key,on_click=callback,args=args,type='primary' if primary else 'secondary',width='stretch')

@st.dialog('使用指南')
def guide():
    st.write('告訴諾亞你的需求，或透過幾個簡單的問題找出偏好。')
    st.write('01｜輸入需求或選擇引導問答\n\n02｜回答問題，探索你的偏好\n\n03｜查看推薦結果與比較')
    st.caption('目前已串接手機資料庫及推薦引擎；部分規格與售價仍可能缺漏。')


@st.cache_resource
def profile_api():
    return ProfileService()


def choose_account(user_id):
    reset()
    S.user_id = user_id
    S.account_selected = True
    S.page = 'check'


DEFAULT_ACCOUNTS = {'user_a': '使用者 A', 'user_b': '使用者 B', 'user_c': '使用者 C'}


def account_connection():
    # UI-owned account directory, separate from Module D's profile tables.
    conn = sqlite3.connect(profile_api().store.path, timeout=5.0)
    try:
        with conn:
            conn.execute("CREATE TABLE IF NOT EXISTS noah_accounts (user_id TEXT PRIMARY KEY, display_name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE)")
    except Exception:
        conn.close()
        raise
    return conn


def account_list():
    with closing(account_connection()) as conn:
        rows = conn.execute('SELECT user_id, display_name FROM noah_accounts ORDER BY rowid').fetchall()
    return {**DEFAULT_ACCOUNTS, **dict(rows)}


def account_name(user_id):
    if not user_id:
        return '訪客'
    if user_id in DEFAULT_ACCOUNTS:
        return DEFAULT_ACCOUNTS[user_id]
    return account_list().get(user_id, '使用者')


def create_account(name):
    name = name.strip()
    if not name or len(name) > 20 or any(ord(c) < 32 for c in name):
        raise ValueError('請輸入 1～20 個字的暱稱。')
    key = name.casefold()
    if key in {n.casefold() for n in (*DEFAULT_ACCOUNTS.values(), '訪客', '新增帳號')}:
        raise ValueError('這個名稱已被使用，請換一個暱稱。')
    uid = 'user_' + uuid4().hex
    try:
        with closing(account_connection()) as conn, conn:
            conn.execute('INSERT INTO noah_accounts VALUES (?, ?, ?)', (uid, name, key))
    except sqlite3.IntegrityError as exc:
        raise ValueError('這個名稱已被使用，請換一個暱稱。') from exc
    return uid


def memory_enabled():
    return bool(S.get('user_id')) and S.get('memory_mode', 'remember') == 'remember'


def run_personalized(state, allow_unverified=False):
    uid = S.get('user_id') if memory_enabled() else None
    result = personalized_result(profile_api() if uid else None, uid, state, allow_unverified)
    if (uid and result.status in ('ready', 'provisional') and result.items
            and S.get('saved_intake') != state):
        save_current_session(profile_api(), uid, state)
        S.saved_intake = state
    return result


def remember_action(slug, action):
    # Call only from an actual button action, never during rendering.
    seen = S.get('feedback_events', set())
    token = (slug, action)
    if token in seen:
        return
    uid = S.get('user_id') if memory_enabled() else None
    if uid:
        record_phone_action(profile_api(), uid, slug, action, S.session_id)
    S.feedback_events = seen | {token}


def feedback_buttons(item, prefix):
    a,b = st.columns(2)
    for col, action, label, like in ((a,'like','♡ 我喜歡這支',True),(b,'dislike','不太適合我',False)):
        with col:
            if st.button(label, key=f'{prefix}_{action}', width='stretch', type='primary' if like else 'secondary', disabled=(item.phone_slug, action) in S.get('feedback_events',set())):
                try:
                    remember_action(item.phone_slug, action)
                    S.liked = {**S.liked, item.phone_slug:like}
                    st.success('諾亞記住你的回饋了！' if memory_enabled() else '已暫存本次回饋，不會更新個人檔案。')
                except Exception as exc:
                    st.error(f'回饋保存失敗：{exc}')
    if item.phone_slug in S.liked:
        st.caption('回饋會用於下次推薦，不會改變本次結果。' if memory_enabled() else '本次回饋不會長期保存。')


def open_profile():
    S.profile_return = S.page
    S.page = 'my_profile'


def switch_account():
    reset()
    S.user_id = None
    S.account_selected = False
    S.page = 'accounts'

nav, account_col, action = st.columns([4,1.5,1],vertical_alignment='center')
with nav: html('<div class="brand"><span class="brandmark">✦</span><span>NOAH <small> / 手機推薦精靈</small></span></div>')
with account_col:
    if S.account_selected and S.page not in ('accounts', 'new_account'):
        button('♡ ' + account_name(S.user_id), 'profile_nav', open_profile)
with action:
    if st.button('使用指南 ↗',key='guide',width='stretch'): guide()
html('<div class="divider"></div>')

if S.page == 'accounts':
    portrait('noah-front.png', True)
    question('今天是誰來許願呢？', '選擇個人檔案，讓諾亞記住你的喜好。')
    try:
        accounts = list(account_list().items())
    except Exception as exc:
        st.error(f'無法讀取新增帳號：{exc}')
        accounts = list(DEFAULT_ACCOUNTS.items())
    cards = [*accounts, (None, '新增帳號')]
    for start in range(0, len(cards), 3):
        for col, (uid, name) in zip(st.columns(3), cards[start:start+3]):
            with col:
                icon = {'user_a':'✦','user_b':'☾','user_c':'♡'}.get(uid, '＋' if uid is None else '✧')
                html(f'<div class="result-card center"><div style="font-size:48px;color:#795d8d">{icon}</div><div class="result-head" style="font-size:22px;overflow-wrap:anywhere">{escape(name)}</div></div>')
                if uid is None:
                    button('＋ 新增帳號', 'new_account', go, ('new_account',))
                else:
                    button('選擇 ' + name, 'account_'+uid, choose_account, (uid,), True)
    st.caption('展示用個人檔案，無密碼驗證。請勿存放私人資料。')
    button('以訪客身分開始', 'guest_account', choose_account, (None,))
    button('← 回封面', 'accounts_back', go, ('home',))

elif S.page == 'new_account':
    portrait('noah-front.png', True)
    question('很高興認識你！', '告訴諾亞，你希望我怎麼稱呼你？')
    with st.form('create_account_form'):
        name = st.text_input('你的暱稱', max_chars=20, placeholder='輸入暱稱')
        submitted = st.form_submit_button('建立個人檔案 ✦', type='primary', width='stretch')
    if submitted:
        try:
            uid = create_account(name)
            S.page = 'accounts'
            st.rerun()
        except Exception as exc:
            st.error(f'無法新增帳號：{exc}')
    button('← 返回使用者選擇', 'new_account_back', go, ('accounts',))

elif S.page == 'my_profile':
    portrait('noah-front.png', True)
    question('我的願望紀錄', account_name(S.user_id))
    if S.user_id:
        try:
            profile = profile_api().get_profile(S.user_id)
            a,b = st.columns(2)
            a.metric('互動次數', profile.event_count)
            b.metric('喜歡的手機', len(profile.favorite_slugs))
            st.subheader('諾亞記得你的喜好')
            visible = [(k,v) for k,v in profile.features.items() if v.status == 'known' and v.weight > 0]
            for key, value in visible:
                html(f'<div class="spec"><span>{escape(str(FEATURES.get(key,key)))}</span><span>{value.weight:.0%}</span></div><div class="bar"><i style="width:{value.weight*100}%"></i></div>')
                st.caption('依互動推估' if not value.confirmed or (value.anchor is not None and abs(value.weight-value.anchor)>1e-9) else '你曾確認的喜好')
            if not visible: st.caption('還沒有記住的偏好，開始許願吧！')
            catalog = {p.slug:p for p in get_phones()}
            st.subheader('你喜歡過的手機')
            for slug in profile.favorite_slugs:
                phone = catalog.get(slug)
                st.write('♡ ' + str(getattr(phone,'name',None) or getattr(phone,'model_name',None) or slug))
            if not profile.favorite_slugs: st.caption('目前還沒有喜歡的手機。')
        except Exception as exc:
            st.error(f'無法載入願望紀錄：{exc}')
    else:
        st.info('訪客模式不保存長期偏好。')
    button('← 返回', 'profile_back', go, (S.get('profile_return','home'),))
    button('切換使用者（結束本次測驗）', 'switch_account', switch_account, primary=True)

elif S.page=='home':
    left,right=st.columns([1.12,1],gap='medium',vertical_alignment='center')
    with left:
        html(f'<div class="hero-art"><span class="star a">✦</span><span class="star b">✧</span><span class="star c">✦</span><img alt="諾亞與神燈" src="{img_data("noah-home.png")}"></div>')
    with right:
        html('<div class="orbit" aria-hidden="true"><div class="phone"></div><div class="phone p2"></div><div class="phone p3"></div></div><div class="eyebrow">YOUR PERSONAL PHONE GENIE</div><div class="hero-title">找到你的<br><em>命定手機！</em></div><p class="sub">不用研究複雜的規格。<br>告訴諾亞你在意什麼，剩下的交給我。</p>')
        button('開始推薦  ✦','start',go,('check' if S.account_selected else 'accounts',),True)
        html('<p class="tiny center">幾個簡單問題・專屬推薦・輕鬆比較</p>')

elif S.page=='check':
    progress(1)
    question('你已經有具體的手機需求了嗎？','例如：預算、續航、拍照，或特別喜歡的功能。')
    a,b,c=st.columns([1,1.3,1],vertical_alignment='center')
    with a: button('是','yes',go,('input',),True)
    with b:
        html(f'''
            <div class="noah-expression">
                <img class="noah-normal"
                     src="{img_data('noah-front.png')}">

                <img class="noah-thinking2"
                     src="{img_data('noah-thinking2.png')}">
            </div>
        ''')
    with c: button('否','no',start_quiz,primary=True)
    html('<p class="tiny center">不知道也沒關係，諾亞會一步一步引導你。</p>')
    button('← 回首頁','backhome',go,('home',))

elif S.page=='input':
    progress(2)
    a,b=st.columns([1,2.2],vertical_alignment='center')
    with a: portrait('noah-thinking.png',True)
    with b: html('<div class="eyebrow">TELL ME YOUR WISH</div><div class="result-head">把你在意的事告訴我！</div><p class="sub">可以自己輸入，也可以點選下方的需求標籤。</p>')
    S.need=st.text_area('你的需求',value=S.need,key='need_widget',placeholder='例如：希望拍照好、續航長，平常也會玩遊戲……',height=120)
    S.tags=st.pills('快速加入需求',list(TAGS),selection_mode='multi',default=S.tags,key='tag_widget')
    st.caption('諾亞將透過 AI 解析你的文字與需求標籤，並整理出適合你的手機偏好。')
    a,b,c=st.columns([1,1,1.3])
    with a: button('← 回上一步','inputback',go,('check',))
    with b: button('直接引導問答','skiptext',start_quiz)
    with c: button('確認需求 →','submitneed',submit_wish,primary=True)
    if S.get("ai_error"):
        st.warning(S.ai_error)


elif S.page == 'ai_loading':

    progress(2)

    portrait('noah-thinking2.png')

    question(
        "諾亞正在理解你的願望……",
        "本機 AI 正在分析你輸入的需求。"
    )

    try:

        with st.spinner("正在進行語意解析……"):

            if "manager" not in S:
                S.manager = create_manager()

            state = create_state(
                mode="conversational"
            )

            S.state, S.ai_tags = parse_wish(
                S.manager,
                S.ai_text,
                state
            )

        S.page = "ai_review"
        st.rerun()

    except Exception as exc:

        st.error(f"需求解析失敗：{exc}")

        button(
            "← 返回文字輸入",
            "ai_error_back",
            go,
            ("input",)
        )



elif S.page == 'ai_review':
    progress(3)
    left, right = st.columns([1, 2.5], vertical_alignment='center')
    with left:
        portrait('noah-front.png', True)
    with right:
        html('<div class="eyebrow">CONFIRM YOUR WISH</div>')
        html('<div class="result-head">這些就是你的願望嗎？</div>')
        st.caption('諾亞整理好你的需求了！看看這些是不是你想要的。')
    if 'manager' in S:
        with st.expander('開發者資訊'):
            st.caption(S.manager.client.get_status_label())

    # 標籤由目前的標準偏好產生，避免累積已被取消的舊標籤。
    def show_tags(state):
        labels = [FEATURES.get(k, k) for k, sig in state.preferences.items()
                  if sig.status == 'known' and sig.weight is not None and sig.weight > 0]
        if labels:
            chips = ''.join(f'<span style="display:inline-block;background:#e8dff2;color:#795d8d;border-radius:999px;padding:6px 14px;margin:4px">{escape(str(label))}</span>' for label in labels)
            html('<div>' + chips + '</div>')
        else:
            st.caption('目前還沒有明確的偏好。')

    st.subheader('你的願望清單')
    st.caption('以下是諾亞目前理解到的偏好。')
    show_tags(S.state)
    state = S.state
    if S.user_id:
        st.subheader('要讓諾亞記住這次的願望嗎？')
        modes = ['remember', 'temporary']
        if 'memory_choice' not in S:
            S.memory_choice = S.get('memory_mode', 'remember')
        S.memory_mode = st.radio(
            '願望記憶方式', modes, key='memory_choice', label_visibility='collapsed',
            format_func=lambda mode: {
                'remember': '記住我的新偏好，供未來推薦使用',
                'temporary': '這次只是臨時需求，不更新我的個人偏好',
            }[mode])
        if memory_enabled():
            st.caption('沿用本次未設定的歷史偏好，並在取得推薦後保存已確認的新偏好及後續回饋。')
        else:
            st.caption('只依照本次願望推薦，不沿用歷史偏好，也不保存本次的需求與手機互動。')
    else:
        st.caption('訪客模式：本次願望與互動不會長期保存。')
    effective_state = state
    if memory_enabled():
        try:
            effective_state = profile_api().seed_state(S.user_id, state)
            inherited = {k:v for k,v in effective_state.preferences.items() if k not in state.preferences and v.status == 'known' and v.weight is not None and v.weight > 0}
            if inherited:
                st.caption('諾亞記得你之前的喜好（本次未設定的項目才會沿用）')
                show_tags(replace(state, preferences=inherited))
        except Exception as exc:
            st.warning(f'暫時無法讀取歷史偏好：{exc}')
    condition_specs = (
        ('brand', '指定品牌', ''),
        ('budget_max_twd', '最高預算', 'NT$'),
        ('min_ram_gb', '最低 RAM', 'GB'),
        ('min_storage_gb', '最低容量', 'GB'),
        ('min_battery_mah', '最低電池容量', 'mAh'),
        ('max_weight_g', '最高重量', 'g'),
        ('min_soc_score', '最低效能分數', ''),
        ('preferred_os', '作業系統', ''),
    )
    known = []
    for key, label, unit in condition_specs:
        value = getattr(state, key, None)
        if value is None:
            continue
        formatted = f'{value:,.10g}' if isinstance(value, (int, float)) else str(value)
        detail = f'NT$ {value:,}' if key == 'budget_max_twd' else f'{formatted} {unit}'.strip()
        known.append(f'{label}：{detail}')
    if known:
        st.caption('已設定的條件')
        chips = ''.join(f'<span style="display:inline-block;background:#e8dff2;color:#795d8d;border-radius:999px;padding:6px 14px;margin:4px">{escape(label)}</span>' for label in known)
        html('<div>' + chips + '</div>')
    next_feature = next_extra_feature(state)
    if next_feature is not None:
        question('我還有一些問題想問問你！', '還有可以補充的偏好。如果目前的需求已足夠，也可以直接開始推薦。')
    else:
        question('我已經整理好你的願望了！', '目前沒有需要繼續追問的偏好，可以直接開始推薦。')
    extra_slot = st.empty()
    # 保留 AI 解析出的全部條件，不再由額外表單覆寫。
    draft = replace(state, intake_complete=False)
    if next_feature is not None:
        if extra_slot.button('♡ 回答諾亞的補充問題', key='extra_start', width='stretch'):
            S.state = draft
            S.extra_history = []
            advance_extra()
            st.rerun()

    a, b = st.columns(2)

    with a:
        button(
            '＋ 補充其他需求',
            'ai_review_continue',
            go,
            ('ai_supplement',)
        )
    with b:
        button('← 重新輸入文字需求', 'edit_ai_text', go, ('input',))
    if st.button('都沒問題，開始尋找命定手機 ✦', type='primary', width='stretch'):
        valid = any(sig.status == 'known' and sig.weight is not None and sig.weight > 0 and sig.confidence > 0 for sig in effective_state.preferences.values())
        if not valid:
            st.warning('請先設定至少一項有點在意以上的偏好。')
        else:
            try:
                S.state = complete_state(draft)
                S.ai_tags = [FEATURES.get(k,k) for k,v in draft.preferences.items() if v.status == 'known' and v.weight is not None and v.weight > 0]
                S.result = run_personalized(S.state, allow_unverified=False)
                S.page = 'real_result'
                st.rerun()
            except Exception as exc:
                st.error(f'推薦失敗：{exc}')

elif S.page == 'ai_supplement':

    progress(3)

    portrait('noah-front.png', True)

    question(
        '還有什麼想告訴諾亞的嗎？',
        '可以補充新的需求，也可以修改原本的想法。'
    )

    text = st.text_area(
        '補充需求',
        key='supplement_text',
        placeholder='例如：預算改成三萬元、希望拍照好一點……',
        height=120
    )

    if st.button(
        '確認補充需求 ✦',
        type='primary',
        width='stretch'
    ):
        if not text.strip():
            st.warning('請先輸入你的需求。')
        else:
            try:
                with st.spinner('諾亞正在整理你的新願望……'):

                    if 'manager' not in S:
                        S.manager = create_manager()
                    mode = S.state.interaction_mode
                    updated_state, S.ai_tags = parse_wish(S.manager, text, S.state)
                    S.state = replace(updated_state, interaction_mode=mode, intake_complete=False)

                S.extra_skipped = []
                S.extra_history = []
                S.page = 'ai_review'
                st.rerun()

            except Exception as exc:
                st.error(f'需求解析失敗：{exc}')

    button(
        '← 返回需求確認',
        'supplement_back',
        go,
        ('ai_review',)
    )

elif S.page == 'extra_quiz':
    progress(3)
    feature = S.extra_feature
    # 選題由 C 決定；文案用對應的五級重要程度題目，避免開放式題目搭配錯誤選項。
    title, hint = next(((t, h) for k, t, h in QUESTIONS if k == feature),
                       (f'你有多重視{FEATURES.get(feature, feature)}？', '請選擇重視程度。'))
    html(f'<div class="eyebrow center">EXTRA QUESTION {len(S.get("extra_history", []))+1:02d}</div>')
    question(title, hint)
    signal = S.state.preferences.get(feature)
    if signal is not None:
        level = ('不確定' if signal.status == 'uncertain' else '不在意' if signal.status == 'indifferent' else next((name for name, weight in IMPORTANCE.items() if weight == signal.weight), str(signal.weight)))
        st.caption('目前設定：' + level + ('（待確認）' if not signal.confirmed else ''))
    else:
        st.caption('目前尚未設定這項偏好。')

    def remember_extra():
        S.extra_history = [*S.get('extra_history', []), (S.state, list(S.get('extra_skipped', [])), S.extra_feature)]

    def extra_answer(choice):
        remember_extra()
        weight = IMPORTANCE[choice]
        option = SimpleNamespace(weight=weight,
            confidence=0.0 if weight is None else 1.0,
            status='uncertain' if weight is None else ('indifferent' if weight == 0 else 'known'),
            confirmed=weight is not None)
        S.state = apply_option(S.state, S.extra_feature, option)
        refresh_extra_tags()
        advance_extra()

    def extra_skip():
        remember_extra()
        S.extra_skipped = list(dict.fromkeys([*S.get('extra_skipped', []), S.extra_feature]))
        advance_extra()

    def extra_previous():
        history = list(S.get('extra_history', []))
        if history:
            S.state, S.extra_skipped, S.extra_feature = history.pop()
            S.extra_history = history
            refresh_extra_tags()
        else:
            S.page = 'ai_review'

    a, b, c = st.columns([1, 1.3, 1], vertical_alignment='center')
    with a:
        button('非常重要', 'yes', extra_answer, ('非常重要',), True)
    with b:
        expression_portrait()
    with c:
        button('不在意', 'no', extra_answer, ('不在意',), True)
    d, e, f = st.columns(3)
    with d:
        button('重要', 'answer_important', extra_answer, ('重要',))
    with e:
        button('不確定', 'answer_unknown', extra_answer, ('不確定',))
    with f:
        button('有點在意', 'answer_slight', extra_answer, ('有點在意',))
    html('<div class="divider"></div>')
    a, b = st.columns(2)
    with a:
        button('← 上一題', 'extra_previous', extra_previous)
    with b:
        button('先跳過這題 →', 'extra_skip', extra_skip)
    button('需求已足夠，返回確認 ✦', 'extra_finish', go, ('ai_review',), True)


elif S.page == 'ai_question_loading':

    progress(3)

    portrait('noah-thinking2.png')

    try:

        with st.spinner("諾亞正在思考下一個問題……"):

            S.ai_question = get_next_question(
                S.manager,
                S.state
            )

        if S.ai_question is None:

            st.success("目前已沒有需要繼續追問的項目。")

            button(
                "返回需求確認",
                "no_more_questions",
                go,
                ("ai_review",)
            )

        else:

            S.page = "ai_quiz"
            st.rerun()

    except Exception as exc:

        st.error(f"問題生成失敗：{exc}")

        button(
            "返回需求確認",
            "question_error_back",
            go,
            ("ai_review",)
        )



elif S.page == 'ai_quiz':

    progress(3)

    q = S.ai_question

    html(
        '<div class="eyebrow center">'
        'DYNAMIC QUESTION'
        '</div>'
    )

    # AI 動態生成的問題
    question(
        q.question,
        "再多告訴諾亞一點你的想法吧！"
    )

    # 諾亞角色
    portrait('noah-front.png', True)

    # 文字輸入框
    st.text_area(
        "你的回答",
        key="ai_answer_widget",
        placeholder="例如：我希望遊戲畫面流暢，不要卡頓……",
        height=120
    )

    # 顯示目前已取得的需求標籤
    if S.ai_tags:

        st.caption("目前已掌握的需求")

        st.write(" ・ ".join(S.ai_tags))

    # 錯誤提示
    if S.get("ai_answer_error"):
        st.warning(S.ai_answer_error)

    a, b = st.columns(2)

    with a:
        button(
            '我不確定',
            'ai_unknown',
            answer_ai,
            (
                next(
                    option for option in q.options
                    if option.label == "不確定"
                ),
            )
        )

    with b:
        button(
            '送出回答 →',
            'submit_ai_answer',
            submit_ai_answer,
            primary=True
        )

    html('<div class="divider"></div>')

    button(
        '需求已足夠，查看推薦 →',
        'ai_finish',
        go,
        ('ai_review',)
    )


elif S.page == 'ai_answer_loading':

    progress(3)

    portrait('noah-thinking2.png')

    question(
        "諾亞正在理解你的回答……",
        "正在整理新補充的需求。"
    )

    try:

        with st.spinner("正在更新你的偏好……"):

            # 將問題與回答一起交給 AI
            text = (
                f"諾亞詢問：{S.ai_question.question}\n"
                f"詢問的特徵：{S.ai_question.feature}\n"
                f"使用者回答：{S.ai_answer_text}"
            )

            # 保留原本的 SessionState
            updated_state, new_tags = parse_wish(
                S.manager,
                text,
                S.state
            )

            S.state = updated_state

            # 合併新舊需求標籤，去除重複
            S.ai_tags = list(
                dict.fromkeys(
                    S.ai_tags + new_tags
                )
            )

        S.pop("ai_answer_widget", None)
        S.pop("ai_answer_text", None)

        S.page = "ai_review"

        st.rerun()

    except Exception as exc:

        st.error(f"回答解析失敗：{exc}")

        button(
            "← 返回問題",
            "ai_answer_back",
            go,
            ("ai_quiz",)
        )




elif S.page == 'quiz_intro':
    progress(2)
    question('了解，沒問題！那我來問問你一些問題！', '不用懂手機規格，照著自己的想法回答就好。')
    portrait('noah-front.png')
    button('好呀，開始吧！ ✦', 'quiz_intro_start', go, ('quiz',), True)
    button('← 回上一步', 'quiz_intro_back', go, ('check',))


elif S.page == 'quiz':
    progress(2 + min(2, S.q // 2))

    feature, title, hint = QUESTIONS[S.q]

    html(f'<div class="eyebrow center">QUESTION {S.q+1:02d} / {len(QUESTIONS):02d}</div>')

    question(title, hint)

    a, b, c = st.columns([1, 1.3, 1], vertical_alignment='center')

    # 左邊大按鈕
    with a:
        button('非常重要', 'yes', answer, ('非常重要',), True)

    # 中間諾亞
    with b:
        expression_portrait()

    # 右邊大按鈕
    with c:
        button('不在意', 'no', answer, ('不在意',), True)

    # 下方三個小按鈕
    d, e, f = st.columns(3)

    with d:
        button('重要', 'answer_important', answer, ('重要',))

    with e:
        button('不確定', 'answer_unknown', answer, ('不確定',))

    with f:
        button('有點在意', 'answer_slight', answer, ('有點在意',))

    html('<div class="divider"></div>')

    button('← 上一題', 'previous', previous)

    if st.button('需求已足夠，查看推薦 →'):
        finish_quiz()
        st.rerun()



elif S.page == 'review':
    # 舊版頁面相容：統一進入願望確認頁，不再顯示規格表單。
    if 'state' not in S:
        S.state = replace(build_state(S.answers, mode='structured', constraints=S.get('structured_constraints', {})), intake_complete=False)
    S.page = 'ai_review'
    st.rerun()


elif S.page == 'real_result':
    result = S.result
    review_page = 'ai_review'
    if S.user_id and not memory_enabled():
        st.caption('臨時願望模式 · 本次需求與回饋不會更新個人檔案。')

    # Only presentation changes here; Module B retains its original ordering.
    if result.status == 'blocked':
        progress(4)
        portrait('noah-thinking2.png', True)
        question('唔……諾亞還缺少一些資料！', '我會保留你的需求，不會擅自放寬條件。')
        st.write('目前還無法確認手機是否符合以下條件：')
        for condition in result.unverified_constraints:
            st.write(f'・{condition}')
        if S.state.budget_max_twd is not None:
            st.write(f'你的最高預算：NT$ {S.state.budget_max_twd:,}')
        if S.state.min_storage_gb is not None:
            st.write(f'你的最低儲存容量：{S.state.min_storage_gb} GB')
        st.caption('可以先看看候選手機，但不保證符合尚未確認的條件。')
        if result.unverified_constraints and st.button('沒關係，先看看候選手機 ✦', key='accept_provisional', type='primary', width='stretch'):
            try:
                S.result = run_personalized(S.state, allow_unverified=True)
                S.pop('result_selection', None)
                st.rerun()
            except Exception as exc:
                st.error(f'暫時無法取得候選手機：{exc}')
        with st.expander('查看詳細原因'):
            for warning in result.warnings:
                if not ('不在意' in str(warning) and any(p in str(warning) for p in ('未納入', '不納入', '不參與', '未參與', '不列入', '未列入'))):
                    st.write(warning)
    elif result.status in ('ready', 'provisional') and result.items:
        progress(5)
        provisional = result.status == 'provisional'
        left, right = st.columns([1, 2.5], vertical_alignment='center')
        with left:
            portrait('noah-home.png', True)
        with right:
            html('<div class="eyebrow">YOUR WISH / RECOMMENDATIONS</div>')
            html('<div class="result-head">' + ('先看看可能適合你的手機！' if provisional else '找到你的命定手機了！') + '</div>')
            st.caption('依照你的願望，整理出以下候選手機。')
        if provisional or result.unverified_constraints:
            st.caption('✧ 這些手機是暫定候選，部分必要條件尚未確認，詳見推薦的評分依據。')
        items = list(result.items)
        signature = tuple((i.phone_slug, i.score, i.data_coverage) for i in items)
        if S.get('result_signature') != signature:
            S.result_signature = signature
            S.result_selection = 0
        idx = S.get('result_selection', 0)
        if not isinstance(idx, int) or not 0 <= idx < len(items):
            idx = 0
        item = items[idx]
        try:
            catalog = {p.slug: p for p in get_phones() if getattr(p, 'slug', None)}
        except Exception:
            catalog = {}
            st.caption('暫時無法取得詳細規格，仍可查看推薦評分。')

        def spec_value(phone, field, unit=''):
            value = getattr(phone, field, None)
            if value is None or value == '' or value == () or value == []:
                return '尚無資料'
            if isinstance(value, (tuple, list)):
                return ' / '.join(str(v) for v in value) + (' ' + unit if unit else '')
            if isinstance(value, (int, float)):
                value = f'{value:,.10g}'
            return str(value) + (' ' + unit if unit else '')

        def score_text(i):
            return '資料不足' if i.score is None else f'{i.score:.2f}%'

        def score_bar(i):
            if i.score is None:
                return ''
            return f'<div class="bar"><i style="width:{max(0,min(100,float(i.score)))}%"></i></div>'

        # Generic silhouettes are intentionally not presented as actual product photos.
        def phone_art(index):
            color = ['#dcd0ed','#c5d7eb','#e1cde9'][index % 3]
            return f'<div class="mini-phone" style="background:{color}" aria-hidden="true"></div><div class="tiny center">機身示意</div>'

        feature_names = {
            'performance': '處理器效能', 'battery': '電池容量',
            'portability': '輕巧程度', 'display': '螢幕細緻度',
            'camera': '拍照能力', 'storage': '儲存容量', 'price': '價格',
        }

        def friendly_note(raw):
            msg = str(raw)
            # 不在意的項目本來就不需要計分，無須逐項列出。
            if '不在意' in msg and any(phrase in msg for phrase in ('未納入', '不納入', '不參與', '未參與', '不列入', '未列入')):
                return None
            for key, label in feature_names.items():
                msg = re.sub(r'\b' + re.escape(key) + r'\b', label, msg, flags=re.I)
            if '尚不確定' in msg or ('不確定' in msg and '未納入' in msg):
                return '你還不確定的偏好，這次先不列入評分。'
            if '部分偏好欄位缺值' in msg or '部分候選手機缺少' in msg:
                return '部分手機缺少你重視的規格，適合度只依已有資料計算。'
            if '缺少官方建議售價' in msg:
                return '目前缺少官方售價，因此價格沒有列入這次評分。'
            msg = msg.replace('Fit Score', '適合度').replace('Data Coverage', '資料完整度').replace('Coverage', '資料完整度').replace('caveats', '注意事項')
            msg = msg.replace('未納入排序', '這次先不列入評分').replace('未納入此項評分', '這次無法評估這項功能')
            return msg

        def show_basis(i):
            with st.expander('了解本次推薦的評分依據'):
                st.write(f'資料完整度：{i.data_coverage:.1%}')
                st.caption('適合度是依你重視的功能與可取得的規格計算的分數，不是購買成功率。資料完整度不影響排序。')
                if provisional or result.unverified_constraints:
                    st.write('部分必要條件尚未確認，因此這些手機僅供參考。')
                    for condition in result.unverified_constraints:
                        st.write('・' + str(condition).replace('預算：缺少台灣官方建議售價', '目前缺少台灣官方建議售價，尚無法確認是否符合你的預算。'))
                notes = list(dict.fromkeys(n for raw in (*result.warnings, *i.caveats) if (n := friendly_note(raw))))
                for note in notes:
                    st.write('・' + note)

        def show_phone_details(i):
            st.markdown('#### 諾亞為什麼推薦它？')
            for reason in i.reasons:
                st.write(f'✓ {reason}')
            if not i.reasons:
                st.caption('目前沒有額外推薦理由。')
            if i.score_breakdown:
                st.markdown('#### 各項偏好表現')
                bars = ''.join(f'<div class="spec"><span>{escape(str(FEATURES.get(k,k)))}</span><span>{v:.1f} / 100</span></div><div class="bar"><i style="width:{max(0,min(100,float(v)))}%"></i></div>' for k,v in i.score_breakdown.items())
                html(bars)
            else:
                st.caption('目前沒有可評估的個別功能分數。')
            st.markdown('#### 手機規格')
            phone = catalog.get(i.phone_slug)
            for field, label, unit in specs:
                st.write(f'{label}：{spec_value(phone, field, unit)}')
            if i.data_coverage < 1:
                st.caption('部分你重視的功能尚未能評估，詳見下方評分依據。')
            show_basis(i)

        @st.dialog('手機詳細資訊')
        def phone_details(index):
            other = items[index]
            html(phone_art(index))
            html(f'<div class="model-name">{escape(str(other.phone_name))}</div><div class="tiny">偏好適合度</div><div class="price">{score_text(other)}</div>{score_bar(other)}')
            if provisional or result.unverified_constraints:
                st.caption('✧ 暫定候選，部分必要條件尚未確認。')
            show_phone_details(other)
            feedback_buttons(other, f'detail_{index}')
            if st.button('返回推薦清單', key='close_phone_details', width='stretch'):
                st.rerun()

        specs = [('brand','品牌',''),('ram_gb','RAM','GB'),('battery_mah','電池容量','mAh'),('weight_g','重量','g'),('soc_score','處理器效能分數',''),('ppi','螢幕 PPI',''),('storage_options_gb','儲存容量選項','GB')]
        phone = catalog.get(item.phone_slug)
        rank_label = f'推薦{idx+1}' + (' · 暫定候選' if provisional else '')
        with st.container(border=True):
            html(f'<div class="eyebrow">✦ {rank_label}</div>')
            a, b = st.columns([1, 2.5], vertical_alignment='center')
            with a:
                html(phone_art(idx))
            with b:
                html(f'<div class="model-name">{escape(str(item.phone_name))}</div><div class="tiny">偏好適合度</div><div class="price">{score_text(item)}</div>{score_bar(item)}')
            show_phone_details(item)
            feedback_buttons(item, 'main_feedback')
        alternatives = [(n,i) for n,i in enumerate(items) if n != idx]
        if alternatives:
            st.subheader('也許你也會喜歡……')
            for start in range(0,len(alternatives),2):
                for col, (n, other) in zip(st.columns(2), alternatives[start:start+2]):
                    with col:
                        with st.container(border=True):
                            html(phone_art(n))
                            html(f'<div class="tiny">推薦{n+1}</div><div class="model-name" style="font-size:18px">{escape(str(other.phone_name))}</div><div class="tiny">偏好適合度</div><div class="price">{score_text(other)}</div>{score_bar(other)}')
                            if other.data_coverage < 1:
                                st.caption('部分偏好未納入評估')
                            if st.button('查看詳細資訊 ↗', key=f'result_select_{n}', width='stretch'):
                                try:
                                    remember_action(other.phone_slug, 'click')
                                except Exception as exc:
                                    st.caption(f'互動紀錄未保存：{exc}')
                                phone_details(n)
        with st.expander('▥ 比較推薦手機的規格'):
            # Known catalog fields only; unavailable fields are never invented.
            specs = [('brand','品牌',''),('ram_gb','RAM','GB'),('battery_mah','電池容量','mAh'),('weight_g','重量','g'),('soc_score','處理器效能分數',''),('ppi','螢幕 PPI',''),('storage_options_gb','儲存容量選項','GB')]
            rows = [{'比較項目':'手機名稱', **{f'#{n+1}':i.phone_name for n,i in enumerate(items)}}, {'比較項目':'偏好適合度', **{f'#{n+1}':score_text(i) for n,i in enumerate(items)}}]
            for field,label,unit in specs:
                rows.append({'比較項目':label, **{f'#{n+1}':spec_value(catalog.get(i.phone_slug),field,unit) for n,i in enumerate(items)}})
            st.dataframe(rows, hide_index=True, width='stretch')
            st.caption('規格以資料庫欄位為準；未取得資料不等於零。電池容量不是實際續航時間。')
    else:
        progress(4)
        portrait('noah-thinking2.png', True)
        question('再調整一下願望吧！', '目前沒有可以顯示的推薦手機。' if result.status != 'needs_input' else '諾亞還需要一些需求資訊。')
        for warning in result.warnings:
            msg = str(warning)
            if '不在意' in msg and any(p in msg for p in ('未納入', '不納入', '不參與', '未參與', '不列入', '未列入')):
                continue
            if '沒有可評估' in msg or '無可評估' in msg:
                st.caption('諾亞目前沒有足夠的手機規格來評估你的願望。可以試著補充你真正重視的效能、電池容量、輕巧程度或螢幕表現；我會保留原本的需求。')
            else:
                st.caption(msg)
        if result.status == 'needs_input' and S.get('saved_intake') != S.state:
            st.caption('本次尚未取得推薦結果，新的願望尚未寫入個人檔案。')
        for condition in result.unverified_constraints:
            st.caption(f'目前無法確認的條件：{condition}')
    a,b = st.columns(2)
    with a:
        button('← 調整願望', 'adjust_real', go, (review_page,))
    with b:
        button('重新測驗', 'realrestart', reset, primary=True)


elif S.page=='result':
    progress(5)
    models=rank(S.answers,S.tags)
    best=models[0]
    left,right=st.columns([1,2.5],vertical_alignment='center')
    with left:
        portrait('noah-home.png')
        html('<div class="center"><div class="eyebrow">WISH GRANTED</div><div class="result-head">找到適合你的方向！</div><p class="sub">這些是依照你的回答整理出的示意機型。</p></div>')
    with right:
        html('<div class="eyebrow">YOUR MATCH</div>')
        bars=''.join(f'<div class="spec"><span>{t}</span><span>{best[k]} / 5</span></div><div class="bar"><i style="width:{best[k]*20}%"></i></div>' for t,k in TAGS.items())
        html(f'<div class="result-card"><span class="tag">✦ 推薦首選・示意</span><div class="mini-phone"></div><div class="model-name">{best["name"]}</div><div class="price">NT$ {best["price"]:,} · {best["type"]}</div>{bars}</div>')
        html('<div class="eyebrow">ALTERNATIVES / 備選機型</div>')
        for col,m in zip(st.columns(3),models[1:]):
            with col: html(f'<div class="alt"><strong>{m["name"]}</strong><div class="tiny">{m["type"]}</div><div class="price" style="font-size:15px">NT$ {m["price"]:,}</div></div>')
        with st.expander('展開規格對比'):
            st.dataframe([{'機型':m['name'],'示意價格':m['price'],**{t:m[k] for t,k in TAGS.items()}} for m in models],hide_index=True,width='stretch')
        def feedback(like): S.liked={**S.liked,best['name']:like}
        a,b=st.columns(2)
        with a: button('♡ 喜歡這個方向','like',feedback,(True,))
        with b: button('不太適合我','dislike',feedback,(False,))
        if best['name'] in S.liked: st.caption('已暫存本次回饋（尚未串接模組 D）。')
        a,b=st.columns(2)
        with a: button('調整需求','adjust',go,('input',))
        with b: button('重新測驗','restart',reset,primary=True)

html('<div class="footer">NOAH ✦ 手機推薦精靈 / SmartPick · AI 系統整合測試</div>')
