import { Aws } from './Aws'
import { useEffect, useState } from 'react'
import { Check, Cpu, Database, FolderOpen, Globe2, LoaderCircle, Plug, PlugZap, RefreshCw, Search, ServerCog, Trash2, PanelsTopLeft } from 'lucide-react'
import { pretty, toggle, toolLabels, type DesktopProps, type Server, type Thread } from './bridge'
import { Confirm, Dialog, IconButton, Switch } from './ui'

type ModalProps = DesktopProps & { close: () => void }

export function Tools({ state, act, thread, close, settings }: ModalProps & { thread: Thread; settings: () => void }) {
  const [selected, setSelected] = useState(thread.tools)
  const allNames = Array.from(new Set([...Object.keys(state.tools), ...selected]))
  return <Dialog title="このスレッドで使えるツール" close={close} wide>
    <div className="dialog-body stack">
      <p>エージェントが選べる候補です。ファイル・コマンド・外部通信の承認は操作の直前に行います。</p>
      <div className="tool-list">{allNames.map(name => {
        const spec = state.tools[name]
        const isWeb = ['web_search', 'fetch_page'].includes(name)
        return <div className="tool-row" key={name}>
          <details>
            <summary><strong>{toolLabels[name] || name}</strong>{isWeb && !thread.web && <small> ・ Web 検索オフ</small>}</summary>
            {spec ? <><p>{spec.description}</p><pre>{pretty(spec.inputSchema)}</pre></> : <small>未接続または未登録です。</small>}
          </details>
          <Switch label={name} active={selected.includes(name)} disabled={state.busy || (!spec && !selected.includes(name))} onClick={() => setSelected(toggle(selected, name))} />
        </div>
      })}</div>
      <button className="text-btn" onClick={settings}><ServerCog size={15}/>検索と MCP サーバーの設定</button>
    </div>
    <footer className="actions"><button onClick={close}>閉じる</button>
      <button className="primary" disabled={state.busy} onClick={async () => {
        if (await act('update', { tools: selected }) !== undefined) close()
      }}>適用</button></footer>
  </Dialog>
}

function Amazon({ state, act }: DesktopProps) {
  const { settings } = state
  const [profile, setProfile] = useState(settings.profile)
  const [region, setRegion] = useState(settings.region)
  const [loading, setLoading] = useState(false)
  const [auth, setAuth] = useState('')
  const [filter, setFilter] = useState('')
  const changed = profile !== settings.profile || region !== settings.region
  const disabled = loading || state.busy
  const filtered = settings.models.filter(m => [m.id,m.name,m.provider].join(' ').toLowerCase().includes(filter.toLowerCase()))
  const save = () => act('settings', { profile: profile.trim(), region: region.trim() })
  async function refresh() {
    setLoading(true)
    if (!changed || await save() !== undefined) await act('models')
    setLoading(false)
  }
  return <div className="stack">
    <h3>Amazon Bedrock</h3>
    {settings.connection!=='__legacy__'?<p>接続先　{settings.spec?.name||'未接続'} ・ {settings.region}　変更は「AWS 接続」で行います。</p>:<>
    <details><summary>はじめて設定する場合</summary>
      <p>① AWS 管理者が、実行する IAM ロールまたは許可セットに、モデル一覧（ListFoundationModels、ListInferenceProfiles）と対象モデルの推論権限（InvokeModel）を付与します。</p>
      <p>② EC2 ではインスタンスにロールを割り当てます。PC では AWS の設定ファイルに登録したプロファイル名を入力し、モデルを使うリージョンを指定します。</p>
      <p>③ 「設定のみ保存」→「認証元を確認」→「設定を保存してモデル一覧を更新」の順に進み、自動選定を許可するモデルにチェックを付けます。コード支援にはツール対応のモデルを選びます。</p>
      <small>推論には AWS の利用料がかかります。Web 検索は任意です。</small>
    </details>
    <div className="fields">
      <label>AWS プロファイル<input value={profile} onChange={e => setProfile(e.target.value)} placeholder="既定の認証設定" /></label>
      <label>リージョン<input value={region} onChange={e => setRegion(e.target.value)} placeholder="ap-northeast-1" /></label>
    </div>
    <small>EC2 や ECS のロールを使う場合はプロファイルを空欄にします。アクセスキーは入力しないでください。</small>
    <div className="row wrap">
      <button disabled={disabled || !region.trim()} onClick={refresh} className="primary"><RefreshCw size={15} className={loading ? 'spin' : ''}/>{loading ? '取得中…' : '設定を保存してモデル一覧を更新'}</button>
      <button disabled={disabled || !changed || !region.trim()} onClick={save}>設定のみ保存</button>
      <button disabled={disabled || changed} onClick={async () => {
        setLoading(true)
        setAuth(await act<string>('auth') || '')
        setLoading(false)
      }}>認証元を確認</button>
    </div>
    {auth && !changed && <p className="notice">{auth}</p>}
    </>}
    {settings.spec&&<button disabled={disabled} onClick={refresh}>モデル一覧を更新</button>}
    <div className="setting-line"><div><b>クロスリージョン推論</b><small>複数リージョンに入力を送信できるモデルを許可します。</small></div>
      <Switch label="クロスリージョン推論" active={settings.cross} disabled={disabled} onClick={() => act('settings', {cross: !settings.cross})}/></div>
    <div className="row wrap"><h3>自動選定の候補 ・ {settings.allowed.length} 件</h3><span className="spacer"/>
      <label className="filter"><Search size={15}/><input type="search" placeholder="モデルを検索" aria-label="モデルを検索" value={filter} onChange={e => setFilter(e.target.value)} /></label></div>
    {!settings.models.length ? <p className="notice">「AWS 接続」の簡単設定なら一覧の取得を省略できます。複数モデルを使う場合は一覧から候補を選んでください。</p> :
      <><small>一覧の取得だけでは推論は行いません。会話やツールへの対応と文脈長はモデル系列からの推定です。</small>
        <div className="model-list">{filtered.map(model => {
          const allowed = settings.allowed.includes(model.id)
          return <label className="model-row" key={model.id}>
            <input type="checkbox" checked={allowed}
              disabled={disabled || changed || (!allowed && (!model.chat || model.available === false || (model.cross && !settings.cross)))}
              onChange={() => act('settings', {allowed: toggle(settings.allowed, model.id)})} />
            <div>
              <b>{model.name}</b> <small>{model.provider}</small>
              <code>{model.id}</code>
              <small>{model.status} ・ 会話 {model.chat ? '対応' : '未確認'} ・ ツール {model.tools ? '対応' : '未確認'}{model.context > 0 && ' ・ 文脈 ' + model.context.toLocaleString()}</small>
              <small>{model.cross ? 'クロスリージョン' : '送信先'} ・ {model.regions.join(', ') || '範囲未確認'}</small>
            </div>
          </label>
        })}{!filtered.length && <p>一致するモデルがありません。</p>}</div></>}
  </div>
}

function WebSearch({ state, act }: DesktopProps) {
  return <div className="stack">
    <h3>Web 検索とページ取得</h3>
    <div className="setting-line"><div><b>Brave Search API</b><small>api.search.brave.com</small></div>
      <span className="badge">{state.searchReady ? 'キー設定済み' : '未設定'}</span></div>
    <p>Brave Search API を契約し、起動前に環境変数 <code>BRAVE_SEARCH_API_KEY</code> にキーを設定して Sumiito を再起動してください。利用量によって料金が発生します。</p>
    <p>承認した検索語は Brave に、ページ取得時は指定した URL のサイトにリクエストを送ります。未設定でも通常の会話は続けられます。</p>
    {state.thread && <div className="setting-line"><div><b>このスレッドで Web 検索を許可</b><small>「ツール」で検索・取得を候補に追加してください。</small></div>
      <Switch label="Web 検索を許可" active={state.thread.web} disabled={state.busy} onClick={() => act('update', {web: !state.thread!.web})}/></div>}
    <div><button disabled={state.busy || !state.thread || !state.searchReady} onClick={() => act('probe')}><PlugZap size={16}/>疎通を確認</button></div>
    <small>確認結果はこのスレッドの起動ログに残ります。</small>
  </div>
}

function Servers({ state, act }: DesktopProps) {
  const { servers } = state.settings
  const [id,setId] = useState('')
  const [command,setCommand] = useState('')
  const [args,setArgs] = useState('')
  const [enabled,setEnabled] = useState(false)
  const [remove,setRemove] = useState('')
  const [editing, setEditing] = useState(false)
  const edit = (id = '', server?: Server) => {
    setId(id); setCommand(server?.command || ''); setArgs(server?.args.join('\n') || '')
    setEnabled(server?.enabled || false); setEditing(!!server)
  }
  const save = async () => {
    const result = await act('server', {id: id.trim(), command: command.trim(), args: args ? args.split(/\r?\n/) : [], enabled})
    if (result !== undefined) edit()
  }
  return <div className="stack">
    <h3>MCP サーバー ・ stdio</h3>
    <p>サーバーはこの端末の OS ユーザー権限で動作します。信頼できるプログラムだけを登録し、引数に認証情報を含めないでください。</p>
    {Object.entries(servers).map(([key, server]) => <section key={key} className="server">
      <div className="row wrap">
        <strong>{key}</strong><span className="badge">{server.enabled ? '有効' : '無効'}</span><span className="spacer"/>
        <button disabled={state.busy || !state.thread || !server.enabled} onClick={() => act('discover',{id:key})}><Plug size={15}/>ツールを取得</button>
        <button onClick={() => edit(key,server)}>編集</button>
        <IconButton icon={Trash2} label={key + ' を削除'} disabled={state.busy} onClick={() => setRemove(key)} />
      </div>
      <pre>{pretty([server.command, ...server.args])}</pre>
      {server.tools.map(spec => <details key={spec.name}><summary>{spec.name}</summary><p>{spec.description}</p><pre>{pretty(spec.inputSchema)}</pre></details>)}
    </section>)}
    <h3>{editing ? '接続設定の編集' : '接続先の追加'}</h3>
    <div className="fields">
      <label>サーバー ID<input value={id} disabled={editing} onChange={e => setId(e.target.value)} placeholder="docs" /></label>
      <label>起動コマンド<input value={command} onChange={e => setCommand(e.target.value)} placeholder="実行ファイル名またはパス" /></label>
    </div>
    <label>引数（1 行に 1 つ）<textarea rows={3} value={args} onChange={e => setArgs(e.target.value)}/></label>
    <div className="row wrap"><Switch label="サーバーを有効にする" active={enabled} onClick={() => setEnabled(!enabled)} />有効にする
      <span className="spacer"/>{editing && <button onClick={() => edit()}>キャンセル</button>}
      <button className="primary" disabled={state.busy || !id.trim() || !command.trim() || (!editing && Object.hasOwn(servers,id.trim()))} onClick={save}>{editing ? '変更を保存' : '登録'}</button>
    </div>
    {remove && <Confirm title="接続先を削除しますか？" action="削除する" close={() => setRemove('')}
      confirm={async () => { if (await act('remove_server',{id:remove}) !== undefined) { if (id === remove) edit(); setRemove('') } }}>
      「{remove}」を使うエージェントは再設定が必要です。
    </Confirm>}
  </div>
}

function LocalSettings({ state, act }: DesktopProps) {
  const [path,setPath] = useState(state.settings.log_dir)
  const [reset,setReset] = useState(false)
  const [revoked,setRevoked] = useState(false)
  return <div className="stack">
    <h3>ログの保存先</h3>
    <label>フォルダ<input placeholder="既定の保存先を使用" value={path} onChange={e => setPath(e.target.value)} /></label>
    <small>現在の保存先 ・ {state.logDir}</small>
    <div className="row wrap">
      <button onClick={async () => { const dir = await act<string>('folder'); if (dir) setPath(dir) }}><FolderOpen size={16}/>選択</button>
      <button onClick={() => setPath('')}>既定に戻す</button>
      <button className="primary" disabled={state.busy || path === state.settings.log_dir} onClick={() => act('settings',{ log_dir:path.trim() })}>保存</button>
    </div>
    <h3>会話の引き継ぎ</h3>
    <p>このスレッドの過去の文脈を次回以降の送信対象から外せます。保存済みの会話や起動ログは端末に残ります。</p>
    <div><button disabled={state.busy || !state.thread || revoked} onClick={() => setReset(true)}>{revoked ? <><Check size={15}/>送信対象から外しました</> : '過去の文脈の送信を取り消す'}</button></div>
    {reset && <Confirm title="過去の文脈の送信を取り消しますか？" action="取り消す" close={() => setReset(false)}
      confirm={async () => { if (await act('revoke') !== undefined) setRevoked(true); setReset(false) }}>
      次のメッセージから新しい文脈で開始します。送信済みの情報は回収できません。
    </Confirm>}
  </div>
}

function Appearance({state,act}: DesktopProps) {
  const [startup, setStartup] = useState<boolean>()
  const [saving, setSaving] = useState(false)
  useEffect(() => { void act<boolean>('startup').then(setStartup) }, [act])
  const [values,set] = useState(() => ({transparency:state.settings.transparency,widget_size:state.settings.widget_size,chat_width:state.settings.chat_width,chat_height:state.settings.chat_height}))
  const ranges = [
    ['transparency','背景の透明度',0,100,1],['widget_size','常駐アイコン',28,84,2],
    ['chat_width','小窓の幅',320,760,10],['chat_height','会話中の高さ',360,900,10],
  ] as const
  return <div className="stack sliders">
    <div className="setting-line"><b>ログイン時に自動起動</b>
      <Switch label="ログイン時に自動起動" active={!!startup} disabled={startup===undefined || saving} onClick={async ()=>{
        setSaving(true)
        const next = await act<boolean>('startup',{enabled:!startup})
        if(next!==undefined) setStartup(next)
        setSaving(false)
      }}/></div>
    {startup && <small>この実行ファイルから常駐アイコンで起動します。移動する前にオフにしてください。</small>}
    {ranges.map(([key,label,min,max,step]) => <label key={key}>{label}<output>{values[key]} {key==='transparency'?'%':'px'}</output>
      <input type="range" aria-label={label} min={min} max={max} step={step} value={values[key]}
        onChange={e=>set({...values,[key]:Number(e.target.value)})} /></label>)}
    <div className="row"><button onClick={()=>set({transparency:12,widget_size:42,chat_width:360,chat_height:460})}>既定に戻す</button>
    <button className="primary" onClick={()=>act('settings',values)}>適用して保存</button></div>
    <small>100% で背景が透明になります。設定と確認画面には背景が残ります。</small>
  </div>
}

const pages = [
  { title: '表示', icon: PanelsTopLeft, view: Appearance },
  { title: 'AWS 接続', icon: Plug, view: Aws }, { title: 'モデル', icon: Cpu, view: Amazon }, { title: 'Web 検索', icon: Globe2, view: WebSearch },
  { title: 'MCP', icon: Plug, view: Servers }, { title: 'データ', icon: Database, view: LocalSettings },
]

export function Settings({ state, act, close, model = false }: ModalProps & {model?: boolean}) {
  const [tab, setTab] = useState(model ? 1 : 0)
  const Page = pages[tab].view
  return <Dialog title="設定" close={close} wide>
    <div className="tabs settings-tabs">
      {pages.map(({title,icon:Icon},i) => <button key={title} aria-pressed={tab === i} onClick={() => setTab(i)}><Icon size={15}/>{title}</button>)}
    </div>
    <div className="dialog-body settings-body" key={tab}><Page state={state} act={act}/></div>
    <footer className="actions">{state.busy && <span className="row"><LoaderCircle className="spin" size={16}/>{state.status}</span>}<button onClick={close}>閉じる</button></footer>
  </Dialog>
}
