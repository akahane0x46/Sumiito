import { useRef, useState } from 'react'
import {
  Background, BaseEdge, Controls, getBezierPath, Handle, MarkerType, Position, ReactFlow, addEdge, useEdgesState, useNodesState,
  type Connection, type Edge, type EdgeProps, type Node, type NodeProps, type ReactFlowInstance,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import {
  ArrowRightToLine, ArrowUpFromLine, Bot, Check, CircleCheck, ClipboardCheck, Copy, Download, FilePenLine,
  FileText, GitBranch, Globe2, ListPlus, Play, Plug, Plus, Repeat2, Save, SquareTerminal, Trash2, Upload,
} from 'lucide-react'
import { pretty, toggle, toolLabels, type Block, type BlockType, type Definition, type DesktopProps } from './bridge'
import { Brand, Confirm, Dialog, IconButton } from './ui'

const blocks = {
  input: { label: '入力', icon: ArrowRightToLine, defaults: {} },
  instruction: { label: '指示', icon: ListPlus, defaults: { text: '' } },
  llm: { label: 'LLM', icon: Bot, defaults: {} },
  tool: { label: 'MCP ツール', icon: Plug, defaults: { name: '', args: {} } },
  search: { label: 'Web 検索', icon: Globe2, defaults: { query: '{{input}}' } },
  file: { label: 'ファイル参照', icon: FileText, defaults: { path: '' } },
  repeat: { label: '繰り返し', icon: Repeat2, defaults: { limit: 2 } },
  condition: { label: '条件分岐', icon: GitBranch, defaults: { test: 'success' } },
  confirm: { label: '利用者確認', icon: ClipboardCheck, defaults: { text: '' } },
  edit: { label: '編集案', icon: FilePenLine, defaults: { path: '', content: '{{result}}' } },
  command: { label: 'コマンド', icon: SquareTerminal, defaults: { argv: [''] } },
  output: { label: '出力', icon: ArrowUpFromLine, defaults: {} },
}
const required: Partial<Record<BlockType, string>> = {
  file: 'read_file', edit: 'edit_file', search: 'web_search', command: 'command',
}
const types = Object.keys(blocks) as BlockType[]
type FlowNode = Node<{ kind: BlockType; config: Block['config'] }, 'block'>

function NodeCard({ data, selected, id }: NodeProps<FlowNode>) {
  const { label, icon: Icon } = blocks[data.kind]
  const config = data.config
  const repeat = data.kind === 'repeat'
  const hint = repeat ? '最大 ' + config.limit + ' 回戻る' : config.name || config.path || config.text || config.query || config.value || (config.test === 'success' ? '終了コードが 0' : id)
  const condition = data.kind === 'condition'
  return <div className={'flow-block ' + data.kind + (selected ? ' selected' : '')}>
    {data.kind !== 'input' && <Handle type="target" position={Position.Left} />}
    <span className="block-icon"><Icon size={20}/></span><div><strong>{label}</strong><small>{String(hint)}</small></div>
    {condition || repeat ? <>
      <Handle type="source" id="yes" position={Position.Right} style={{top:'26%'}}><span>{repeat ? '戻る' : 'はい'}</span></Handle>
      <Handle type="source" id="no" position={Position.Right} style={{top:'74%'}}><span>{repeat ? '終了' : 'いいえ'}</span></Handle>
    </> : data.kind !== 'output' && <Handle type="source" position={Position.Right} />}
  </div>
}

const nodeTypes = { block: NodeCard }
function Wire(props: EdgeProps) {
  const { sourceX:x, sourceY:y, targetX:tx, targetY:ty } = props
  let path = getBezierPath(props)[0]
  if (tx < x) {
    // Leave enough clearance for labels and for the two ports on a branch.
    const mid = Math.abs(ty-y)<75 ? Math.min(y,ty)-68 : (ty+y)/2
    path = `M${x} ${y} H${x+20} V${mid} H${tx-20} V${ty} H${tx}`
  }
  return <BaseEdge id={props.id} path={path} markerEnd={props.markerEnd} style={props.style} />
}
const edgeTypes = { wire: Wire }
const edgeOptions = { type:'wire', markerEnd: {type:MarkerType.ArrowClosed, color:'#719c92'}, style:{stroke:'#719c92',strokeWidth:2} }
const toNodes = (def: Definition): FlowNode[] => def.nodes.map(node => ({
  id: node.id, type: 'block', data: {kind: node.type, config: node.config}, position: {x:node.x,y:node.y},
}))
const toEdges = (def: Definition): Edge[] => def.edges.map((edge,i) => ({
  id: 'e' + i, source:edge.source, target:edge.target, sourceHandle:edge.branch, ...edgeOptions,
}))
const uniqueId = (prefix: string) => prefix + '_' + Date.now().toString(36)
const isStandard = (id: string) => ['research','coding'].includes(id)
function blank(): Definition {
  return {schema:1, id:uniqueId('agent'), name:'新しいエージェント', version:'1.0.0', role:'依頼を確認し、日本語で回答してください。', tools:[],
    nodes:[{id:'start',type:'input',x:0,y:0,config:{}},{id:'answer',type:'output',x:420,y:0,config:{}}],
    edges:[{source:'start',target:'answer'}]}
}

function BlockSettings({ node, tools, change }: {
  node: FlowNode; tools: DesktopProps['state']['tools']; change: (config: Block['config']) => void
}) {
  const {kind,config} = node.data
  const update = (patch: Block['config']) => change({...config,...patch})
  const input = (key: string, label: string, rows = 1, placeholder = '') => {
    const props = { value:String(config[key] ?? ''), placeholder,
      onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => update({[key]: e.target.value}) }
    return <label>{label}{rows > 1 ? <textarea rows={rows} {...props} /> : <input {...props}/>}</label>
  }
  const [json, setJson] = useState(pretty(config.args || {}))
  return <div className="stack">
    <small>{node.id}</small>
    {kind === 'input' && <p>会話欄で入力した依頼が、最初のブロックに渡されます。</p>}
    {kind === 'instruction' && input('text','直前の結果に加える指示',5)}
    {kind === 'llm' && input('text','モデルへの入力',5,'空欄なら直前の結果を使用')}
    {kind === 'tool' && <>
      <label>ツール<select value={String(config.name)} onChange={e => update({name:e.target.value})}>
        <option value="">選択してください</option>
        {Object.keys(tools).map(name => <option key={name}>{name}</option>)}
      </select></label>
      {!!config.name && <details><summary>引数の仕様</summary><pre>{pretty(tools[String(config.name)]?.inputSchema || '未登録です')}</pre></details>}
      <label>引数（JSON オブジェクト）<textarea className="mono" value={json} rows={6} onChange={e => {
        const text = e.target.value
        setJson(text)
        try { update({args:JSON.parse(text)}) } catch { update({args:text}) }
      }} /></label>
      {(!config.args || typeof config.args !== 'object' || Array.isArray(config.args)) && <small className="danger-text">JSON オブジェクトで指定してください。</small>}
    </>}
    {kind === 'search' && input('query','検索語')}
    {(kind === 'file' || kind === 'edit') && input('path','プロジェクト内の相対パス')}
    {kind === 'edit' && input('content','変更後の全文',7)}
    {kind === 'repeat' && <>
      <label>最大で戻る回数（1〜10）<input type="number" min={1} max={10} value={Number(config.limit)} onChange={e => update({limit:Number(e.target.value)})} /></label>
      <small>「戻る」はもう一度行う手順の先頭へ、「終了」は上限時の処理へつなぎます。途中で終了するには直前に条件分岐を置きます。承認は毎回必要です。</small>
    </>}
    {kind === 'condition' && <>
      <label>分岐条件<select value={String(config.test)} onChange={e => change(e.target.value === 'success' ? {test:'success'} : {test:e.target.value,value:config.value || ''})}>
        <option value="success">終了コードが 0</option><option value="contains">文字列を含む</option><option value="starts_with">指定した文字列で始まる</option><option value="equals">文字列と一致</option>
      </select></label>
      {config.test === 'success' ? <small>コマンドの直後に接続してください。</small> : input('value','比較する文字列')}
    </>}
    {kind === 'confirm' && input('text','利用者に確認する内容',5)}
    {kind === 'command' && <label>プログラムと引数（1 行に 1 つ）<textarea className="mono" rows={5} placeholder={'python\n-m\npytest'}
      value={(config.argv as string[]).join('\n')} onChange={e => update({argv:e.target.value.split('\n')})}/></label>}
    {kind === 'output' && input('text','出力する文章',5,'空欄なら直前の結果を使用')}
    <small className="pre">{'{{input}}　最初の入力\n{{result}}　直前の結果\n{{exit_code}}　終了コード\n{{iteration}}　現在の回数（初回は 1）'}</small>
  </div>
}

export default function Editor({ state, act }: DesktopProps) {
  const initial = state.agents.find(a => a.id === state.thread?.agent) || state.agents[0] || blank()
  const [base, setBase] = useState(initial)
  const [originalId, setOriginalId] = useState(initial.id)
  const [nodes, setNodes, onNodesChange] = useNodesState(toNodes(initial))
  const [edges, setEdges, onEdgesChange] = useEdgesState(toEdges(initial))
  const [selected, setSelected] = useState('')
  const [pending, setPending] = useState<Definition>()
  const [confirm, setConfirm] = useState<'delete' | 'save'>()
  const [dry, setDry] = useState(false)
  const [testText, setTestText] = useState('')
  const [result, setResult] = useState('')
  const [notice, setNotice] = useState('')
  const [dirty, setDirty] = useState(false)
  const flow = useRef<ReactFlowInstance<FlowNode,Edge> | null>(null)
  const board = useRef<HTMLDivElement>(null)
  const readOnly = isStandard(originalId)
  const custom = state.agents.some(a => a.id === originalId) && !readOnly
  const current = nodes.find(node => node.id === selected)
  const definition: Definition = {
    ...base,
    nodes:nodes.map(n => ({id:n.id,type:n.data.kind,x:n.position.x,y:n.position.y,config:n.data.config})),
    edges:edges.map(e => ({source:e.source,target:e.target,...(e.sourceHandle ? {branch:e.sourceHandle as 'yes' | 'no'} : {})})),
  }
  const modified = () => { setDirty(true); setNotice('') }
  const update = (patch: Partial<Definition>) => { modified(); setBase(prev => ({...prev,...patch})) }
  const fit = () => setTimeout(() => flow.current?.fitView({duration:240,padding:0.18,maxZoom:1.05}),40)

  function load(def: Definition, unsaved = false) {
    setOriginalId(unsaved ? '' : def.id)
    setBase(def); setNodes(toNodes(def)); setEdges(toEdges(def)); setSelected(''); setPending(undefined)
    setNotice(''); setDirty(unsaved); setTestText(''); setResult(''); fit()
  }
  function askToLoad(def: Definition, unsaved = false) {
    if (dirty) { setPending(def); return }
    load(def,unsaved)
  }
  function copy() {
    load({...definition, id:uniqueId('copy'), name:definition.name + ' のコピー'},true)
  }
  function addBlock(kind: BlockType) {
    if (!flow.current || !board.current || readOnly) return
    const bounds = board.current.getBoundingClientRect()
    const center = flow.current.screenToFlowPosition({x:bounds.left+bounds.width/2,y:bounds.top+bounds.height/2})
    const link = edges.find(e => e.selected)
    const from = nodes.find(n => n.id === link?.source)
    const target = nodes.find(n => n.id === link?.target)
    const insert = link && from && target && !['input','output'].includes(kind)
    const pos = insert ? { x:from.position.x + 260, y:from.position.y } : { x:center.x-85, y:center.y-32 }
    if (!insert) while (nodes.some(n => Math.abs(n.position.x-pos.x)<170 && Math.abs(n.position.y-pos.y)<80)) pos.y += 100
    const id = uniqueId(kind)
    setNodes([...nodes.map(node => ({...node,selected:false,
      position:insert && node.position.x >= target.position.x ? {...node.position,x:node.position.x+260} : node.position})),
      {id,type:'block',position:pos,data:{kind,config:{...blocks[kind].defaults}},selected:true}])
    if (insert) setEdges([...edges.filter(e => e.id !== link.id),
      {...link, target:id, selected:false},
      {id:'next_'+id, source:id,target:target.id,sourceHandle:kind==='condition'?'yes':kind==='repeat'?'no':undefined,...edgeOptions}])
    const name = required[kind]
    if (name && !base.tools.includes(name)) update({tools:[...base.tools,name]})
    setSelected(id); modified(); fit()
  }
  function connect(c: Connection) {
    if (readOnly) return
    setEdges(list => addEdge({...c,...edgeOptions},list.filter(e => e.source !== c.source || (e.sourceHandle || null) !== c.sourceHandle)))
    modified()
  }
  function changeConfig(config: Block['config']) {
    setNodes(list => list.map(n => n.id === selected ? {...n,data:{...n.data,config}} : n))
    const name = String(config.name || '')
    if (name && !base.tools.includes(name)) update({tools:[...base.tools,name]})
    modified()
  }
  function removeSelected() {
    if (readOnly) return
    setNodes(list => list.filter(n => n.id !== selected))
    setEdges(list => list.filter(e => !e.selected && e.source !== selected && e.target !== selected))
    setSelected(''); modified()
  }
  async function save() {
    setConfirm(undefined)
    if (await act('save_agent',{definition}) !== undefined) {
      setOriginalId(base.id); setDirty(false); setNotice('保存しました')
    }
  }
  return <div className="editor">
    <header className="editor-head row">
      <Brand/><i/><h2>エージェント編集</h2><span className="spacer"/>
      <button onClick={async () => { const def = await act<Definition>('import'); if (def) askToLoad(def,true) }}><Upload/>取込</button>
      <button onClick={() => act('export',{definition})}><Download/>書出</button>
      <button onClick={async () => { const answer = await act<string>('validate',{definition}); if (answer !== undefined) setNotice(answer || '検証に成功しました') }}><CircleCheck/>検証</button>
      <button onClick={() => { setDry(true); setResult('') }}><Play/>模擬実行</button>
      <button className="primary" disabled={readOnly} onClick={() => state.agents.some(a => a.id === base.id) ? setConfirm('save') : save()}><Save/>保存</button>
    </header>
    <div className="editor-bar row">
      <select aria-label="定義を選択" value={state.agents.some(a => a.id === originalId) ? originalId : ''}
        onChange={e => { const def = state.agents.find(a => a.id === e.target.value); if (def) askToLoad(def) }}>
        <option value="" disabled>編集中 ・ {base.name}</option>
        {state.agents.map(a => <option key={a.id} value={a.id}>{a.name} ・ {a.version}</option>)}
      </select>
      <button onClick={() => askToLoad(blank(),true)}><Plus/>新規</button><button onClick={copy}><Copy/>複製</button>
      {custom && <IconButton icon={Trash2} label="定義を削除" onClick={() => setConfirm('delete')} />}
      <span className="spacer"/>
      {notice && <small role="status" className="success row"><Check size={14}/>{notice}</small>}
      {readOnly && <small>標準定義は複製して編集できます</small>}
      {dirty && <span className="badge">未保存</span>}
    </div>
    <div className="editor-content">
      <nav className="palette scroll">
        <h3>ブロック</h3>
        {types.map(type => {
          const {label,icon:Icon} = blocks[type]
          return <button disabled={readOnly} key={type} onClick={() => addBlock(type)}><Icon size={16}/>{label}<Plus size={13}/></button>
        })}
      </nav>
      <div className="board" ref={board}>
        <ReactFlow<FlowNode,Edge> nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes}
          onInit={instance => { flow.current = instance }} fitView fitViewOptions={{maxZoom:1.05,padding:0.18}} minZoom={0.1} maxZoom={2}
          nodesDraggable={!readOnly} nodesConnectable={!readOnly} deleteKeyCode={readOnly ? null : ['Delete','Backspace']}
          onNodesChange={changes => {
            if (changes.some(c => c.type === 'position' || c.type === 'remove')) modified()
            onNodesChange(changes)
          }}
          onEdgesChange={changes => {
            if (changes.some(c => c.type === 'remove')) modified()
            onEdgesChange(changes)
          }} onConnect={connect} onPaneClick={() => setSelected('')} onEdgeClick={() => setSelected('')}
          onNodeClick={(_,node) => setSelected(node.id)}>
          <Background color="#cad8d2" gap={18} size={1.3}/><Controls showInteractive={false}/>
        </ReactFlow>
        <div className="board-hint">{edges.some(e => e.selected) && !readOnly
          ? <button onClick={removeSelected}><Trash2 size={14}/>接続を削除</button>
          : readOnly ? 'ブロックを選んで内容を確認' : '端子をドラッグして接続 ・ 線を選んでブロックを挿入'}</div>
      </div>
      <section className="inspector scroll">
        <div className="row"><h3>{current ? blocks[current.data.kind].label : 'エージェント設定'}</h3><span className="spacer"/>
          {current && <button className="text-btn" onClick={() => setSelected('')}>全体に戻る</button>}
        </div>
        <fieldset disabled={readOnly} className="stack">
          {current ? <>
            <BlockSettings key={current.id} node={current} tools={state.tools} change={changeConfig}/>
            <button className="danger-text" onClick={removeSelected}><Trash2/>ブロックを削除</button>
          </> : <>
            <label>名前<input value={base.name} onChange={e => update({name:e.target.value})} /></label>
            <div className="fields"><label>ID<input value={base.id} disabled={custom} onChange={e => update({id:e.target.value})} /></label>
              <label>バージョン<input value={base.version} onChange={e => update({version:e.target.value})} /></label></div>
            <label>役割と回答形式<textarea rows={6} value={base.role} onChange={e => update({role:e.target.value})}/></label>
            <h3>使用するツール</h3>
            <div className="checks">{Array.from(new Set([...Object.keys(state.tools),...base.tools])).map(name => <label key={name}>
              <input type="checkbox" checked={base.tools.includes(name)} onChange={() => update({tools:toggle(base.tools,name)})}/>
              {toolLabels[name] || name}{!state.tools[name] && '（未登録）'}
            </label>)}</div>
            <small>認証情報・絶対パスは記載できません。実行時の承認は別途必要です。</small>
          </>}
        </fieldset>
      </section>
    </div>
    {dry && <Dialog title="模擬実行" close={() => setDry(false)}>
      <div className="dialog-body stack"><p>外部通信、ファイルの変更、プログラムの起動は行いません。</p>
        <label>テスト入力<textarea rows={3} value={testText} onChange={e => setTestText(e.target.value)} /></label>
        {result && <pre role="status">{result}</pre>}
      </div>
      <footer className="actions"><button onClick={() => setDry(false)}>閉じる</button>
        <button className="primary" onClick={async () => {setResult(''); setResult(await act<string>('dry',{definition,text:testText}) || '')}}><Play/>試す</button></footer>
    </Dialog>}
    {pending && <Confirm title="未保存の変更を破棄しますか？" action="破棄して開く" close={() => setPending(undefined)}
      confirm={() => load(pending,!state.agents.includes(pending))}>編集中の定義から「{pending.name}」に切り替えます。</Confirm>}
    {confirm === 'save' && <Confirm title="定義を上書きしますか？" action="上書き保存" close={() => setConfirm(undefined)} confirm={save}>ID「{base.id}」の定義を更新します。</Confirm>}
    {confirm === 'delete' && <Confirm title="定義を削除しますか？" action="削除する" close={() => setConfirm(undefined)} confirm={async () => {
      if (await act('remove_agent',{id:originalId}) !== undefined) { setConfirm(undefined); load(state.agents.find(a => isStandard(a.id))!) }
    }}>「{base.name}」の個人用定義を削除します。</Confirm>}
  </div>
}
