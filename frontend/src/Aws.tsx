import { useEffect, useRef, useState } from 'react'
import { Check, Clipboard, KeyRound, RefreshCw, Search } from 'lucide-react'
import { toggle, type AwsSpec, type DesktopProps, type Model } from './bridge'
import { Switch } from './ui'

type Sources = {profiles:string[];region:string;starter:string;path:string;env_default:string}
type Preview = {token:string;status:string;source:string;principal:string;spec:AwsSpec;allowed:string[];cross:boolean;edit:boolean;model?:Model;can_default?:boolean}
type Diagnosis = {models:Model[];warnings:string[];request:string}
type Device = {ticket:string;url:string;code:string;interval:number;seconds:number}
type Account = {account_id:string;account_name:string}
const blank:AwsSpec = {name:'dev',profile:'',mode:'direct',region:'ap-northeast-1',role:'',account_id:'',account_name:'',sso_region:'ap-northeast-1',start_url:''}

function Request({text}:{text:string}) {
  const [copied,setCopied]=useState(false)
  return <div className="stack">
    <label>管理者への依頼文<textarea readOnly rows={7} value={text} onFocus={e=>e.target.select()}/></label>
    <button onClick={async()=>{try{await navigator.clipboard.writeText(text);setCopied(true)}catch{setCopied(false)}}}>
      {copied?<Check size={14}/>:<Clipboard size={14}/>}{copied?'コピーしました':'依頼文をコピー'}</button>
    <small>コピーできない場合は本文を選択してください。AWS 側の変更や契約は行いません。</small>
  </div>
}

export function Aws({state,act}:DesktopProps) {
  const [sources,setSources]=useState<Sources>()
  const [mode,setMode]=useState<'home'|'existing'|'quick'>('home')
  const [draft,setDraft]=useState<AwsSpec>(blank)
  const [useRole,setUseRole]=useState(false)
  const [quick,setQuick]=useState({role:'',profile:'',region:'',model:''})
  const [makeDefault,setMakeDefault]=useState(true)
  const [manual,setManual]=useState('')
  const [edit,setEdit]=useState(false)
  const [search,setSearch]=useState('')
  const [busy,setBusy]=useState(false)
  const [note,setNote]=useState('')
  const [device,setDevice]=useState<Device>()
  const [accounts,setAccounts]=useState<Account[]>([])
  const [roles,setRoles]=useState<string[]>([])
  const [preview,setPreview]=useState<Preview>()
  const [diagnosis,setDiagnosis]=useState<Diagnosis>()
  const [allowed,setAllowed]=useState<string[]>([])
  const [cross,setCross]=useState(false)
  const [request,setRequest]=useState('')
  const [filter,setFilter]=useState('')
  const top=useRef<HTMLDivElement>(null)
  const disabled=busy||state.busy
  const current=state.thread?.connection
  const selected=state.connections.find(s=>s.name===current)
  const change=(patch:Partial<AwsSpec>)=>setDraft(d=>({...d,...patch}))
  const scroll=()=>{const area=top.current?.closest('.settings-body');if(area)area.scrollTop=0}
  useEffect(()=>{void act<Sources>('aws_sources').then(setSources)},[act])
  useEffect(scroll,[mode,preview,diagnosis,device])
  useEffect(()=>{
    if(!device) return
    let active=true
    let timer:number
    const poll=async()=>{
      const res=await act<{done:boolean;interval:number;saved:boolean}>('aws_poll',{ticket:device.ticket})
      if(!active)return
      if(res&&!res.done){timer=window.setTimeout(poll,res.interval*1000);return}
      setDevice(undefined)
      if(res?.done){
        setNote(res.saved?'ログイン済み ・ OS の資格情報ストアを使用します。':'安全な保存先なし。メモリ内のみです。再起動・別プロセスでは再ログインが必要です。')
        await listAccounts()
      }
    }
    timer=window.setTimeout(poll,device.interval*1000)
    return ()=>{active=false;window.clearTimeout(timer);void act('aws_cancel',{ticket:device.ticket})}
  },[device,act])
  useEffect(()=>()=>{if(preview)void act('aws_cancel',{token:preview.token})},[preview,act])
  const run=async<T,>(fn:()=>Promise<T>)=>{setBusy(true);try{return await fn()}finally{setBusy(false)}}
  function begin(next:typeof mode,spec?:AwsSpec){
    setMode(next);setDraft(spec?{...blank,...spec}:{...blank,name:'dev'})
    setEdit(!!spec);setPreview(undefined);setDiagnosis(undefined);setRequest('');setNote('')
    setAccounts([]);setRoles([]);setSearch('');setDevice(undefined);setFilter('');setManual('')
  }
  const ref={start_url:draft.start_url,sso_region:draft.sso_region}
  async function listAccounts(){
    await run(async()=>{
      const rows=await act<Account[]>('aws_accounts',ref)
      if(rows){setAccounts(rows);setRoles([]);change({account_id:'',role:''});setSearch('')}
    })
  }
  const inspect=()=>run(async()=>{
    const p=await act<Preview>('aws_preview',{...draft,edit})
    if(p){setPreview(p);setCross(p.cross);setAllowed(p.allowed);setDiagnosis(undefined);setNote('')}
  })
  const quickCheck=()=>run(async()=>{
    const p=await act<Preview>('aws_quick',{...quick,role:useRole?quick.role.trim():'',mode:useRole?'assume':'direct'})
    if(p){setMode('quick');setPreview(p);setAllowed(p.allowed);setCross(false);setNote('');setMakeDefault(!!p.can_default)}
  })
  const permission={token:preview?.token,confirmed:true}
  const diagnose=()=>run(async()=>{
    const res=await act<Diagnosis>('aws_diagnose',permission)
    if(res){
      setDiagnosis(res);setRequest('')
      setAllowed(old=>old.filter(id=>res.models.some(m=>m.id===id&&m.chat&&m.available!==false)))
    }
  })
  const selection={...permission,allowed,cross,make_default:mode==='quick'&&makeDefault}
  const save=()=>run(async()=>{
    const name=await act<string>('aws_save',selection)
    if(name){begin('home');setQuick({role:'',profile:'',region:'',model:''});setUseRole(false);setNote('「'+name+'」を保存しました。設定を閉じてメッセージを送れます。')}
  })
  const status=(action:string,name?:string)=>run(async()=>{
    const text=await act<string>(action,{name})
    setNote(text||'接続を確認できませんでした。再ログイン後に接続を選び直してください。')
    scroll()
  })
  const field=(key:keyof AwsSpec,label:string,placeholder='')=><label>{label}<input autoComplete="off"
    value={draft[key]||''} placeholder={placeholder} onChange={e=>{
      if(key==='start_url'||key==='sso_region'){setAccounts([]);setRoles([]);change({account_id:'',role:''})}
      change({[key]:e.target.value})
    }}/></label>
  const matches=(v:string)=>v.toLowerCase().includes(search.toLowerCase())
  const finder=<label className="filter"><Search/><input type="search" value={search} onChange={e=>setSearch(e.target.value)} aria-label="アカウントを検索" placeholder="アカウント名・12 桁の ID"/></label>
  const home=<button disabled={busy} onClick={()=>begin('home')}>戻る</button>
  const filtered=diagnosis?.models.filter(m=>(m.id+' '+m.name).toLowerCase().includes(filter.toLowerCase()))||[]
  return <div className="stack aws" ref={top}>
    {busy&&<small role="status">AWS に確認中…</small>}
    {state.thread?.pending&&<p className="notice">「{state.thread.pending}」への切替を保留中です。送信を止めています。接続を選び直してください。</p>}
    {note&&<div className="pre notice">{note}</div>}
    {mode==='home'?<>
      {selected&&<>
        <div><h3>{selected.name} ・ {selected.region}</h3>
          <small>{selected.account_id}　{selected.role||'現在の権限'}　{state.settings.allowed.join('、')||'モデル未選択'}</small>
        </div>
        <div className="row wrap"><button disabled={disabled} onClick={()=>status('aws_status')}>接続情報</button>
          <button disabled={disabled} onClick={()=>status('aws_disconnect')}>接続を解除</button></div>
      </>}
      <details open={!selected} className="quick-aws"><summary>{selected?'別の接続を追加':'簡単設定'}</summary>
        <div className="stack">
          <p>この端末の AWS 設定を使います。<br/>設定済みならログインは不要です。</p>
          <small>{quick.region||sources?.region} ・ {quick.model||'Amazon Nova Lite'}</small>
          <div className="setting-line"><b>別のロールを使う</b>
            <Switch label="別のロールを使う" active={useRole} disabled={disabled} onClick={()=>setUseRole(!useRole)}/></div>
          {useRole&&<label>切替先のロール ARN<input value={quick.role} autoComplete="off" onChange={e=>setQuick({...quick,role:e.target.value})} placeholder="arn:aws:iam::012345678901:role/BedrockRole"/></label>}
          <details><summary>プロファイル・リージョン・モデルを変更</summary>
            <label>AWS プロファイル名<input value={quick.profile} autoComplete="off" onChange={e=>setQuick({...quick,profile:e.target.value})} placeholder="端末の標準認証" list="local-profiles"/></label>
            <datalist id="local-profiles">{sources?.profiles.map(p=><option value={p} key={p}/>)}</datalist>
            <label>Bedrock リージョン<input value={quick.region} onChange={e=>setQuick({...quick,region:e.target.value})} placeholder="AWS 設定から取得"/></label>
            <label>基盤モデル ID<input value={quick.model} onChange={e=>setQuick({...quick,model:e.target.value.trim()})} placeholder={sources?.starter}/></label>
            <small>同じリージョンの会話モデルを使用します。推論プロファイルは詳細設定で選べます。</small>
          </details>
          <button className="primary" disabled={disabled||!state.thread||(useRole&&!quick.role.trim())} onClick={quickCheck}>接続先を確認</button>
        </div>
      </details>
      <button disabled={disabled||!state.thread} onClick={()=>begin('existing')}>詳細設定・SSO・モデル一覧</button>
      {!!state.connections.length&&<>{finder}{state.connections.filter(s=>matches(s.name+s.account_name+s.account_id)).map(s=>
        <section className="server stack" key={s.name}>
          <b>{s.name} ・ {s.account_name}（{s.origin}）</b><small>{s.account_id}　{s.role||'直接使用'}　{s.region}</small>
          <div className="row wrap">
            <button disabled={disabled||!state.thread} onClick={()=>status('aws_use',s.name)}>この接続を使う</button>
            <button disabled={disabled} onClick={()=>begin('existing',s)}>編集・再診断</button>
          </div>
        </section>)}</>}
      {sources?.env_default&&sources.env_default!=='__legacy__'&&<small>新しいスレッドは {sources.env_default} を使います。<br/>{sources.path}</small>}
    </>:mode==='quick'&&preview?<div className="stack quick-confirm"><h3>AWS 認証に成功しました</h3>
      <div className="quick-summary"><b>{preview.spec.account_id} ・ {preview.spec.region}</b>
        <small>{preview.spec.role?'認証元':'現在の権限を直接使用'}　{preview.source}</small>
        {preview.spec.role&&<small>切替先　{preview.principal}</small>}
        <code>{preview.model?.id}</code>
      </div>
      {preview.can_default&&<label className="quick-default"><input type="checkbox" checked={makeDefault} onChange={e=>setMakeDefault(e.target.checked)}/>新しいスレッドでも使う</label>}
      <small>推論権限は未確認です。送信すると料金が発生する場合があります。</small>
      <div className="row">{home}<button className="primary" disabled={disabled} onClick={save}>この設定で使う</button></div>
      <details><summary>認証情報と更新状態</summary><div className="pre">{preview.status}</div></details>
    </div>:device?<>
      <h3>手元のブラウザで認証</h3>
      <p>下の URL を開き、コードを照合してください。自分で開始した認証だけを承認してください。</p>
      <code className="selectable">{device.url}</code><strong className="selectable">{device.code}</strong>
      <small>有効時間 {device.seconds} 秒 ・ AWS の承認を待っています。</small>
      <button onClick={()=>setDevice(undefined)}>認証を中止</button>
    </>:preview?<>
      <h3>{diagnosis?'3　モデルと配信先を選ぶ':'2　認証主体を確認'}</h3>
      <b>{preview.spec.name} ・ {preview.spec.account_name!==preview.spec.account_id&&preview.spec.account_name+' ・ '}{preview.spec.account_id}</b>
      <div className="pre">{preview.status}</div>
      {!diagnosis?<><p>この権限でモデル一覧と利用条件を確認します。推論・契約・IAM 変更は行いません。</p>
        <button className="primary" disabled={disabled} onClick={diagnose}>確認してモデル一覧を取得</button></>:<>
        {diagnosis.warnings.map((w,i)=><p className="notice" key={i}>{w}</p>)}
        <button disabled={disabled} onClick={diagnose}><RefreshCw size={14}/>再診断</button>
        <div className="setting-line"><b>クロスリージョン推論</b><Switch label="複数リージョンを許可" active={cross} disabled={busy} onClick={()=>{
          if(cross)setAllowed(old=>old.filter(id=>!diagnosis.models.find(m=>m.id===id)?.cross))
          setCross(!cross);setRequest('')
        }}/></div>
        <small>選択中 {allowed.length} 件 ・ 実際の推論可否は送信まで未確認です。コード調査にはツール対応を選んでください。</small>
        <input type="search" aria-label="モデルを絞り込む" placeholder="モデル名または ID" value={filter} onChange={e=>setFilter(e.target.value)}/>
        <div className="model-list">{filtered.map(m=><label className="model-row" key={m.id}>
          <input type="checkbox" checked={allowed.includes(m.id)} disabled={busy||!m.chat||(m.cross&&!cross)}
            onChange={()=>{setAllowed(toggle(allowed,m.id));setRequest('')}}/>
          <div><b>{m.name}</b><code>{m.id}</code><small>{m.status} ・ ツール {m.tools?'対応':'未確認'}</small>
            <small>配信先 {m.regions.join(', ')||'未確認'}{m.cross?' ・ 複数リージョン':''}</small></div>
        </label>)}</div>
        {!filtered.length&&<small>表示できるモデルがありません。</small>}
        {(!diagnosis.models.length||!!diagnosis.warnings.length)&&<div className="stack">
          <label>一覧を使わず、基盤モデル ID で指定<input value={manual} placeholder={sources?.starter} onChange={e=>setManual(e.target.value.trim())}/></label>
          <button disabled={disabled} onClick={()=>run(async()=>{
            const model=manual||sources?.starter
            const data=await act<Diagnosis>('aws_regional',{...permission,model})
            if(data&&model){setDiagnosis(data);setAllowed([model]);setFilter('');setRequest('')}
          })}>このモデルを選択</button>
        </div>}
        {diagnosis.models.some(m=>allowed.includes(m.id)&&m.available===false)&&<small>利用できないモデルを含みます。権限案を確認し、対応後に再診断するか、対象のチェックを外してください。</small>}
        <button className="primary" disabled={disabled||!allowed.length||diagnosis.models.some(m=>allowed.includes(m.id)&&m.available===false)} onClick={save}>{preview.edit?'既存の接続を更新して使用':'保存してこのスレッドで使用'}</button>
        {preview.edit&&<small>この接続名を使う他のスレッドにも接続設定の変更が反映されます。</small>}
        {[false,true].map(simulate=><button disabled={busy} key={String(simulate)} onClick={()=>run(async()=>{
          const result=await act<string>('aws_policy',{...selection,simulate})
          if(result)setRequest(result)
        })}>{simulate?'IAM で権限をシミュレーション':'権限案と依頼文を表示'}</button>)}
        {!!request&&<Request text={request}/>}
      </>}
      <button disabled={busy} onClick={()=>{setPreview(undefined);setDiagnosis(undefined)}}>入力に戻る</button>{home}
    </>:<>
      <h3>詳細設定</h3>
      <small>パスワードやキーは入力しません。ルートユーザーしかない場合は、AWS で日常用のユーザーまたはロールを先に準備してください。</small>
      {!edit?field('name','接続名'):<b>{draft.name} の編集</b>}
      {field('region','Bedrock リージョン','ap-northeast-1')}
      <label>使用する権限<select value={draft.mode} onChange={e=>{setAccounts([]);setRoles([]);change({mode:e.target.value as AwsSpec['mode'],role:'',account_id:'',account_name:'',profile:''})}}>
        <option value="direct">現在の権限を直接使用</option>
        <option value="assume">指定した IAM ロールへ切替</option>
        <option value="sso">SSO の割当ロールを使用</option>
      </select></label>
      {draft.mode==='sso'?<>
        {field('start_url','AWS アクセスポータル開始 URL','https://….awsapps.com/start')}
        {field('sso_region','SSO リージョン')}
        <div className="row wrap"><button disabled={busy} onClick={()=>run(async()=>setDevice(await act<Device>('aws_login',ref)))}><KeyRound size={14}/>SSO ログイン</button>
          <button disabled={busy} onClick={listAccounts}>アカウントを取得</button></div>
        {!!accounts.length&&<>{finder}<label>割当アカウント<select value={draft.account_id} onChange={e=>{
          const account_id=e.target.value;change({account_id,role:''});setRoles([])
          if(account_id)void run(async()=>setRoles(await act<string[]>('aws_roles',{...ref,account_id})||[]))
        }}><option value="">ID を選択</option>{accounts.filter(a=>matches(a.account_id+a.account_name)).map(a=>
          <option key={a.account_id} value={a.account_id}>{a.account_name} ・ {a.account_id}</option>)}</select></label></>}
        {!!roles.length&&<label>割当ロール<select value={draft.role} onChange={e=>change({role:e.target.value})}>
          <option value="">ロールを選択</option>{roles.map(r=><option key={r}>{r}</option>)}</select></label>}
        {draft.role&&<small>{draft.account_id} ・ {draft.role}</small>}
      </>:<>
        <label>認証元の AWS プロファイル<input list="aws-profiles" value={draft.profile} placeholder="空欄で EC2 ロール等の標準認証" onChange={e=>change({profile:e.target.value})}/></label>
        <datalist id="aws-profiles">{sources?.profiles.map(p=><option value={p} key={p}/>)}</datalist>
        <details><summary>個人アカウントでブラウザ認証する</summary>
          <p>日常用のユーザーまたはロールに SignInLocalDevelopmentAccess 相当の権限が必要です。AWS CLI 2.32.0 以上を用意し、ターミナルで <code>aws login --profile sumiito</code> を実行します。VM は <code>--remote</code> を付けます。ブラウザで認証後、上の欄に sumiito を入力します。内蔵 SSO に AWS CLI は不要です。</p>
        </details>
        {field('account_name','アカウントの別名（任意）')}
        {field('account_id',draft.account_name?'12 桁の ID（新しい別名・同名の場合は必須）':'12 桁の ID（直接使用・ARN なら省略可）')}
        {draft.mode==='assume'&&field('role','ロール名または ARN','team/BedrockRole')}
      </>}
      <button className="primary" disabled={disabled||(draft.mode!=='direct'&&!draft.role)} onClick={inspect}>認証元と接続先を確認</button>
      {home}
    </>}
  </div>
}
