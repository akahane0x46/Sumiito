import { useRef, type PointerEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { AlertCircle } from 'lucide-react'
import { useDesktop, type Act } from './bridge'
import { Dialog, Mark } from './ui'
import { Chat } from './Chat'
import Editor from './Editor'
import './style.css'

const [view = 'chat',...params] = (location.hash.slice(1) || 'chat').split('&')

const alpha = new URLSearchParams(params.join('&')).get('alpha')
if (alpha !== null) document.documentElement.style.setProperty('--surface', String(1-Number(alpha)/100))

function Widget({ act }: { act: Act }) {
  const drag = useRef<{ dx: number; dy: number; startX: number; startY: number; moved: boolean } | null>(null)
  function start(e: PointerEvent<HTMLButtonElement>) {
    if (e.button !== 0) return
    e.currentTarget.setPointerCapture(e.pointerId)
    drag.current = { dx: e.clientX, dy: e.clientY, startX: e.screenX, startY: e.screenY, moved: false }
  }
  function move(e: PointerEvent<HTMLButtonElement>) {
    const p = drag.current
    if (!p || (!p.moved && Math.hypot(e.screenX - p.startX, e.screenY - p.startY) < 5)) return
    p.moved = true
    void act('drag', { x: e.screenX - p.dx, y: e.screenY - p.dy })
  }
  return <button className="widget" title="Sumiito を開く ・ ドラッグで移動" aria-label="Sumiito を開く"
    onPointerDown={start} onPointerMove={move} onPointerCancel={() => { drag.current = null }}
    onClick={e => { if (!drag.current?.moved || e.detail === 0) void act('chat'); drag.current = null }}>
    <Mark size={46} />
  </button>
}

function App() {
  const { state, act, error, setError } = useDesktop(view !== 'widget')
  if (view === 'widget') return <Widget act={act} />
  const loading = <div className="empty"><Mark size={20} /></div>
  return <>
    {!state ? loading : view === 'editor' ? <Editor state={state} act={act} /> : <Chat state={state} act={act} />}
    {error && <Dialog title="処理を完了できませんでした" close={() => setError('')}>
      <div className="dialog-body danger-text row"><AlertCircle size={18} /><div role="alert" className="pre">{error}</div></div>
      <footer className="actions"><button onClick={() => setError('')}>閉じる</button></footer>
    </Dialog>}
  </>
}

createRoot(document.getElementById('root')!).render(<App />)
