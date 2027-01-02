import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import {
  ArrowUpRight, Boxes, Check, ChevronDown, ChevronRight, CircleHelp, Clipboard, Clock3,
  Ellipsis, Folder, FolderOpen, History, LoaderCircle, MessageCircle, Minus, Pencil, Pin,
  PinOff, Plus, Power, Search, Settings2, ShieldCheck, SlidersHorizontal, Square, Trash2,
} from 'lucide-react'
import { formatTime, pretty, type DesktopProps, type Message, type Snapshot, type Thread } from './bridge'
import { Confirm, Dialog, IconButton, Mark } from './ui'
import { Settings, Tools } from './Settings'

type Panel = 'models' | 'settings' | 'tools' | 'delete' | 'rename' | 'project' | 'quit' | 'menu' | 'threads' | 'logs'
const labels: Record<string, string> = {
  running:'実行中', success:'完了', waiting:'確認待ち', approved:'許可', denied:'拒否', stopped:'停止',
  failed:'失敗', unknown:'結果不明', open:'利用中', closed:'終了', run:'依頼', model:'モデル', usage:'使用量',
  block:'ブロック', tool:'ツール', command:'コマンド', agent:'エージェント', output:'出力', approval:'操作の確認',
  destination:'AWS の認証主体と履歴の送信先', read:'ファイルの参照', edit:'変更の適用', bedrock:'Bedrock への送信', save_output:'出力の保存',
  mcp_start:'MCP サーバーの起動', mcp_call:'MCP ツールの使用', web_search:'Web 検索', fetch_page:'ページの取得', confirm:'確認'
}
const display = (value: string) => labels[value] || value

function MessageBody({ text }: { text: string }) {
  // Render only text and local formatting. Model output cannot create links, images or controls.
  return <div className="message-text">{text.split(/```/).map((part, index) => index % 2
    ? <pre key={index}>{part.replace(/^[\w+.-]*\r?\n/, '')}</pre>
    : <span key={index}>{part.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/).map((s, i) =>
      s.startsWith('**') && s.endsWith('**') ? <strong key={i}>{s.slice(2, -2)}</strong>
        : s.startsWith('`') && s.endsWith('`') ? <code key={i}>{s.slice(1, -1)}</code> : s)}</span>
  )}</div>
}

function MessageView({ item }: { item: Message }) {
  const [copied, setCopied] = useState(false)
  const [copyError, setCopyError] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(item.text)
      setCopied(true)
      setTimeout(() => setCopied(false), 1600)
    } catch { setCopyError(true) }
  }
  return <article className={'message ' + item.role} data-run={item.run}>
    <header className="row">
      {item.role === 'assistant' && <Mark size={24} />}
      <b>{item.role === 'user' ? 'あなた' : item.role === 'assistant' ? 'Sumiito' : 'システム'}</b>
      <time>{formatTime(item.at, true)}</time>
      <IconButton icon={copied ? Check : Clipboard} onClick={copy} label={copied ? 'コピーしました' : '本文をコピー'} />
    </header>
    {copyError && <small>本文を選択してコピーしてください。</small>}
    <MessageBody text={item.text} />
    {!!item.sources?.length && <details className="sources" open>
      <summary>出典 ・ {item.sources.length} 件</summary>
      {item.sources.map((src, i) => <div key={i}><strong>{i + 1}. {src.title}</strong> <time>{formatTime(src.at, true)}</time><div className="selectable">{src.url}</div></div>)}
    </details>}
    {item.model && <details className="metadata">
      <summary>{item.model}</summary>
      <p>{item.reason}</p><p>{item.usage ? '入力 ' + item.usage.inputTokens + ' ・ 出力 ' + item.usage.outputTokens + ' トークン' : 'トークン数は未取得'}</p>
    </details>}
  </article>
}

function Logs({ state, jump, focus }: { state: Snapshot; jump: (run: string) => void; focus?: string }) {
  const [active, setActive] = useState(focus || state.session)
  return <div className="logs">


    {!state.logs.length && <p>起動ログはありません。</p>}
    {[...state.logs].sort((a,b) => b.opened.localeCompare(a.opened)).map(session => {
      const events = state.events.filter(ev => ev.session === session.id)
      const selected = active === session.id
      return <section className="session" key={session.id}>
        <button className="session-head" aria-expanded={selected} onClick={() => setActive(selected ? '' : session.id)}>
          {selected ? <ChevronDown /> : <ChevronRight />}
          <span className="badge">{session.ui.toUpperCase()}</span>
          <strong>{formatTime(session.opened, true)}</strong>
          <span>{session.id === state.session ? '今回' : session.id === state.last?.id ? '前回の作業' : display(session.status)}</span>
          <small>{events.length} 件</small>
        </button>
        {selected && <div className="session-body">
          <dl>{[
            ['実行先', session.host + ' ・ Sumiito ' + session.version],
            ['フォルダ', session.project || '未指定'],
            ['AWS 接続',session.connection==='__legacy__'?'従来の設定':session.connection],
            ['開始時の設定', session.agent + ' ・ ' + session.model],
            ['セッション', session.id],
            ['終了', session.closed ? formatTime(session.closed, true) : session.status],
          ].map(([name,value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
          {session.summary && <div className="handoff pre">{session.summary}</div>}
          {!events.length && <p className="muted">この回の実行記録はありません。</p>}
          {events.map(event => <details key={event.id} className="event">
            <summary><time>{formatTime(event.at)}</time> <b>{display(event.kind)}</b> ・ {display(event.status)}</summary>
            <pre>{pretty(event.detail)}</pre>
            {event.run && state.messages.some(m => m.run === event.run) &&
              <button className="text-btn" onClick={() => jump(event.run)}><MessageCircle size={14}/>関連する会話を開く</button>}
          </details>)}
        </div>}
      </section>
    })}
  </div>
}

function Choice({ label, value, options, onChange, disabled }: {
  label: string; value: string; options: { id: string; name: string }[]; onChange: (v: string) => void; disabled: boolean
}) {
  return <label className="compact-select" title={label + ' ・ ' + value}>
    <span>{options.find(o => o.id === value)?.name || value}</span><ChevronDown />
    <select aria-label={label} disabled={disabled} value={value} onChange={e => onChange(e.target.value)}>
      {!options.some(o => o.id === value) && <option value={value}>{value}</option>}
      {options.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}
    </select>
  </label>
}

function EditThread({ act, thread, close, project }: Pick<DesktopProps,'act'> & { thread: Thread; close: () => void; project: boolean }) {
  const [value, setValue] = useState(project ? thread.project || '' : thread.title)
  const [folders, setFolders] = useState(thread.folders)
  const [report, setReport] = useState(thread.report_dir || '')
  const setRoot = (path: string) => {
    if (path !== value) { setFolders([]); setReport(''); setValue(path) }
  }
  const choose = async (apply: (path: string) => void) => {
    const path = await act<string>('folder')
    if (path) apply(path)
  }
  return <Dialog title={project ? '作業フォルダ' : 'スレッド名の変更'} close={close}>
    <div className="dialog-body stack">
      {!project ? <label>スレッド名<input autoFocus value={value} onChange={e => setValue(e.target.value)} /></label> : <>
        <div className="workspace">
          <label>1　プロジェクト<input value={value} placeholder="クローン済みのフォルダ" onChange={e=>setRoot(e.target.value)}/></label>
          <IconButton label="プロジェクトを選択" icon={FolderOpen} onClick={()=>choose(setRoot)}/>
          {value && <IconButton label="指定を解除" icon={Trash2} onClick={()=>setRoot('')}/>}
        </div>
        {folders.map((path,i)=><div className="workspace" key={path}>
          <span>{i+2}　{path}</span>
          <IconButton icon={Trash2} label={`フォルダ ${i+2} を外す`} onClick={()=>setFolders(folders.filter((_,n)=>i!==n))}/>
        </div>)}
        <button disabled={!value || folders.length>=15} onClick={()=>choose(path=>{if(path!==value && !folders.includes(path)) setFolders([...folders,path])})}><Plus size={14}/>作業フォルダを追加</button>
        <div className="workspace">
          <label>調査レポートの保存先<input disabled={!value} value={report} placeholder="任意 ・ 既存のフォルダ" onChange={e=>setReport(e.target.value)}/></label>
          <IconButton label="保存先を選択" disabled={!value} icon={FolderOpen} onClick={()=>choose(setReport)}/>
          {report && <IconButton label="保存先を解除" icon={Trash2} onClick={()=>setReport('')}/>}
        </div>
        {value && !thread.project && thread.agent==='research' && <small>保存すると「コーディング」に切り替わります。</small>}
        <small>例「ログインできない原因を調べ、保存先に調査.md をまとめて」。参照、送信、書き込みはその都度確認します。</small>
        {!!thread.project && thread.project!==value && <small>プロジェクトを変更すると追加フォルダと保存先の指定がリセットされます。</small>}
      </>}
    </div>
    <footer className="actions"><button onClick={close}>キャンセル</button>
      <button className="primary" disabled={!project && !value.trim()} onClick={async () => {
        if (await act('update', project ? { project: value.trim() || null, folders, report_dir: report.trim() || null } : { title: value.trim() }) !== undefined) close()
      }}>保存</button></footer>
  </Dialog>
}

export function Chat({ state, act }: DesktopProps) {
  const [panel, setPanel] = useState<Panel>()
  const [query, setQuery] = useState('')
  const [deciding, setDeciding] = useState(false)
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [last, setLast] = useState(false)
  const { thread, approval, settings } = state
  const editor = useRef<HTMLTextAreaElement>(null)
  const transcript = useRef<HTMLDivElement>(null)
  const close = () => setPanel(undefined)
  const visibleThreads = state.threads.filter(t => t.title.toLowerCase().includes(query.toLowerCase()))
  const expanded = !!(panel || approval || state.messages.length || state.busy || draft.length > 90 || draft.split('\n').length > 3)
  useEffect(() => { void act('layout',{expanded}) }, [expanded,act])
  useEffect(() => { close(); setDraft(''); setQuery(''); setLast(false) }, [thread?.id])
  useEffect(() => { if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight }, [state.messages.length])
  useEffect(() => {
    const key = (e: globalThis.KeyboardEvent) => {
      if (e.key === 'Escape' && !e.isComposing && !document.querySelector('dialog[open]')) void act('collapse')
    }
    window.addEventListener('keydown',key)
    return () => window.removeEventListener('keydown',key)
  },[act])
  const decide = async (allow: boolean) => {
    if (!approval || deciding) return
    setDeciding(true)
    await act('approve', { id: approval.id, allow })
    setDeciding(false)
  }
  const switchThread = async (id?: string) => {
    if (id === thread?.id && id) { close(); return }
    if (await act(id ? 'open' : 'new', id ? {id} : {}) !== undefined) close()
  }
  const locked = state.busy || sending
  const change = (args: Partial<Thread>) => act('update',args)
  async function send() {
    if (!draft.trim() || locked) return
    if (setup) { setPanel('models'); return }
    setSending(true)
    if (await act('send', { text: draft }) !== undefined) setDraft(current => current === draft ? '' : current)
    setSending(false)
  }
  function keyDown(e: KeyboardEvent) {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !e.nativeEvent.isComposing) {
      e.preventDefault()
      void send()
    }
  }
  const models = settings.models.filter(m => m.chat && (!m.cross || settings.cross) && m.available !== false)
  const setup = thread && thread.model === 'auto' && !settings.allowed.length && state.agents.find(a=>a.id===thread.agent)?.nodes.some(n=>n.type==='llm')
  function jump(run: string) {
    close()
    requestAnimationFrame(() => {
      const el = Array.from(document.querySelectorAll<HTMLElement>('[data-run]')).find(e => e.dataset.run === run)
      el?.scrollIntoView({block:'center'})
      el?.animate([{background:'#d2ede1'},{background:'transparent'}],{duration:1300})
    })
  }
  return <div className="desktop" style={{backgroundColor:'rgba(255,254,250,'+(1-settings.transparency/100)+')'}}>
    <header className="strip">
      <span className="pywebview-drag-region grip" title="ドラッグして移動"><Mark size={21}/></span>
      <button className="thread-name" aria-label="スレッド一覧" title="スレッド一覧・過去の会話" onClick={()=>setPanel('threads')}>
        <span>{!thread || thread.title==='新しいスレッド' ? 'Sumiito' : thread.title}</span><ChevronDown/>
      </button>
      <span className="spacer pywebview-drag-region"/>
      <IconButton icon={Plus} label="新しいスレッド" disabled={locked} onClick={()=>switchThread()}/>
      <IconButton icon={History} label="起動ログ" disabled={!thread} onClick={()=>{setLast(false);setPanel('logs')}}/>
      <IconButton icon={Ellipsis} label="メニュー" onClick={()=>setPanel('menu')}/>
      <IconButton icon={Minus} label="常駐表示に折りたたむ" onClick={()=>act('collapse')}/>
    </header>
    {thread ? <>
      {state.last && <button className="previous" onClick={()=>{setLast(true); setPanel('logs')}}>
        <Clock3/><b>前回の作業</b><span>{state.last.summary || formatTime(state.last.opened,true)}</span><ChevronRight/>
      </button>}
      {!!state.messages.length && <div className="transcript scroll" ref={transcript}>
        {state.messages.map(m=><MessageView key={m.id} item={m}/>)}
      </div>}
      {state.busy && <small role="status" className="progress row"><LoaderCircle className="spin" size={13}/>{state.status}</small>}
      {state.held && !state.busy && <button className="text-btn" onClick={()=>{setDraft(state.held!.prompt);editor.current?.focus()}}>未送信の入力を戻す</button>}
      <div className="notepad">
        <textarea ref={editor} aria-label="メッセージ" placeholder="相談したいことを入力…" value={draft} onChange={e=>setDraft(e.target.value)} onKeyDown={keyDown} rows={2}/>
        {state.busy ? <IconButton className="halt" label="停止" onClick={()=>act('stop')} icon={Square}/> :
          <IconButton className="submit" icon={ArrowUpRight} label="送信" title="送信（Ctrl / ⌘ + Enter）" disabled={!draft.trim() || sending} onClick={send}/>}
      </div>
      <footer className="corner-foot">
        <Choice label="エージェント" value={thread.agent} options={state.agents} onChange={agent=>change({agent})} disabled={locked}/>
        {setup ? <button className="setup" onClick={()=>setPanel('models')}>AWS 接続</button> :
          <Choice label="モデル" value={thread.model} options={[{id:'auto',name:'自動'},...models]} disabled={locked} onChange={model=>change({model})}/>}
        <span className="spacer"/>
        <button className="location" aria-label="作業フォルダ" title={state.host+' ・ '+(thread.project || 'フォルダを指定')} disabled={locked} onClick={()=>setPanel('project')}>
          <Folder/><span>{thread.project?.split(/[\\/]/).pop() || 'フォルダ'}{thread.folders.length ? ' +' + thread.folders.length : ''}</span></button>
        <IconButton icon={SlidersHorizontal} label="ツール" onClick={()=>setPanel('tools')}/>
      </footer>
    </> : <div className="empty"><button onClick={()=>setPanel('threads')}>スレッドを選択してください</button></div>}
    {panel === 'menu' && <Dialog title="Sumiito" close={close}>
      <div className="dialog-body menu-list">
        <small>{state.host} ・ {thread?.project || '作業フォルダ未指定'}</small>
        <button onClick={()=>setPanel('settings')}><Settings2/>設定</button>
        <button onClick={()=>setPanel('threads')}><MessageCircle/>履歴一覧</button>
        <button onClick={()=>{close();void act('editor')}}><Boxes/>エージェント編集</button>
        <button onClick={()=>act('settings',{topmost:!settings.topmost})}>{settings.topmost?<PinOff/>:<Pin/>}{settings.topmost?'最前面を解除':'最前面に固定'}</button>
        {thread && <>
          <button disabled={locked} onClick={()=>setPanel('project')}><Folder/>作業フォルダ</button>
          <button disabled={locked} onClick={()=>setPanel('rename')}><Pencil/>スレッド名を変更</button>
          <button onClick={()=>setPanel('delete')}><Trash2/>スレッドを削除</button>
        </>}
        <button className="danger-text" onClick={()=>setPanel('quit')}><Power/>アプリを終了</button>
      </div></Dialog>}
    {panel === 'threads' && <Dialog title="スレッド" close={close}>
      <div className="dialog-body stack">
        <label className="filter"><Search/><input type="search" aria-label="スレッド名を検索" placeholder="スレッドを検索" value={query} onChange={e=>setQuery(e.target.value)}/></label>
        <nav className="menu-list history-list">
          {visibleThreads.map(t=><button key={t.id} aria-current={thread?.id===t.id?'page':undefined}
            title={t.title+'　初回 '+(t.first_model||'未選択')+'　現在 '+t.model} disabled={locked && thread?.id!==t.id} onClick={()=>switchThread(t.id)}>
            <MessageCircle/><span className="history-label">{t.title}<small>{t.connection==='__legacy__'?'標準':t.connection==='__offline__'?'未接続':t.connection} ・ 初回 {t.first_model || '未選択'} ・ 現在 {t.model==='auto'?'自動':t.model}</small></span><time>{formatTime(t.updated,true)}</time></button>)}
          {!visibleThreads.length && <p className="muted">スレッドはありません。</p>}
        </nav>
      </div>
    </Dialog>}
    {panel === 'logs' && <Dialog title="起動ログ" close={close} wide><div className="dialog-body">
      <Logs state={state} focus={last?state.last?.id:undefined} jump={jump}/>
    </div></Dialog>}
    {(panel === 'settings' || panel === 'models') && <Settings state={state} act={act} close={close} model={panel==='models'}/>}
    {panel === 'tools' && thread && <Tools state={state} thread={thread} act={act} close={close} settings={() => setPanel('settings')} />}
    {(panel === 'rename' || panel === 'project') && thread && <EditThread act={act} thread={thread} project={panel === 'project'} close={close}/>}
    {panel === 'delete' && thread && <Confirm title="スレッドを削除しますか？" action="削除する" close={close}
      confirm={async () => { if (await act('delete', {id:thread.id}) !== undefined) close() }}>
      <strong>「{thread.title}」</strong><p>メッセージ {state.messages.length} 件と起動ログ {state.logs.length} 回分、関連する実行記録が削除されます。元に戻せません。</p>
      {state.busy && <p>進行中の処理に停止を要求します。送信済みの内容や適用済みの変更は取り消せません。</p>}
    </Confirm>}
    {panel === 'quit' && <Confirm title="Sumiito を終了しますか？" action="終了する" close={close} confirm={() => act('quit')}>
      {state.busy ? '現在の処理に停止を要求します。実行済みの操作は取り消せません。' : '常駐アイコンも閉じます。保存された会話は次回の起動時に開けます。'}
    </Confirm>}
    {approval && <Dialog key={approval.id} title="操作の確認" wide>
      <div className="dialog-body stack">
        <h3 className="row"><CircleHelp size={18}/>{display(approval.kind)}</h3>

        <pre className="approval">{pretty(approval.detail)}</pre>
        <small>内容と送信先を確認してください。許可は今回の操作にのみ有効です。</small>
      </div>
      <footer className="actions"><button disabled={deciding} onClick={() => decide(false)}>拒否</button>
        <button disabled={deciding} className="primary" onClick={() => decide(true)}><ShieldCheck size={16}/>今回のみ許可</button></footer>
    </Dialog>}
  </div>
}
