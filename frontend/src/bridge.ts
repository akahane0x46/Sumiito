import { useCallback, useEffect, useRef, useState } from 'react'

export type Thread = {
  connection:string; pending:string|null; first_model:string|null
  id: string; title: string; project: string | null; folders: string[]; report_dir: string | null; agent: string; model: string
  web: boolean; tools: string[]; updated: string
}
export type Message = {
  id: string; role: 'user' | 'assistant' | 'system'; text: string; at: string; run: string
  model?: string; reason?: string; usage?: { inputTokens: number; outputTokens: number }
  sources?: { title: string; url: string; at: string }[]
}
export type Session = {
  connection:string; id: string; ui: string; host: string; version: string; opened: string; closed: string | null
  project: string | null; agent: string; model: string; summary: string; status: string
}
export type LogEvent = { id: string; session: string; run: string; kind: string; status: string; detail: unknown; at: string }
export type Model = {
  id: string; name: string; provider: string; tools: boolean; chat: boolean; cross: boolean
  regions: string[]; status: string; available: boolean | null; context: number
}
export type Tool = { name: string; description: string; inputSchema: object }
export type Server = { command: string; args: string[]; enabled: boolean; tools: Tool[] }
export type AwsSpec = {
  name:string; profile:string; region:string; account_name:string; account_id:string; role:string
  mode:'direct'|'assume'|'sso'; start_url?:string; sso_region?:string; origin?:string
}
export type Settings = {
  connection:string; unavailable?:boolean; spec?:AwsSpec
  profile: string; region: string; allowed: string[]; cross: boolean; models: Model[]
  servers: Record<string, Server>; log_dir: string; topmost: boolean
  widget_size: number; chat_width: number; chat_height: number; transparency: number
}
export type BlockType = 'input' | 'instruction' | 'llm' | 'tool' | 'search' | 'file' | 'repeat' | 'condition' | 'confirm' | 'edit' | 'command' | 'output'
export type Block = { id: string; type: BlockType; x: number; y: number; config: Record<string, unknown> }
export type Definition = {
  schema: 1; id: string; name: string; version: string; role: string; tools: string[]
  nodes: Block[]; edges: { source: string; target: string; branch?: 'yes' | 'no' }[]
}
export type Snapshot = {
  connections:AwsSpec[]; held?:{id:string;prompt:string}
  host: string; version: string; threads: Thread[]; thread: Thread | null; session: string
  messages: Message[]; logs: Session[]; last: Session | null; events: LogEvent[]
  agents: Definition[]; tools: Record<string, Tool>; settings: Settings
  approval: { id: string; kind: string; detail: unknown } | null
  busy: boolean; status: string; searchReady: boolean; logDir: string
}
type Args = Record<string, unknown>
type Reply = { ok: boolean; data?: unknown; error?: string }
export type Act = <T = null>(action: string, args?: Args) => Promise<T | undefined>
export type DesktopProps = { state: Snapshot; act: Act }
declare global {
  interface Window { pywebview?: { api: { call: (action: string, args: Args) => Promise<Reply> } } }
}

async function call<T>(action: string, args: Args): Promise<T> {
  const api = window.pywebview?.api
  if (!api?.call) throw new Error('デスクトップとの接続を待っています。')
  const result = await api.call(action, args)
  if (!result.ok) throw new Error(result.error || '処理に失敗しました。')
  return (result.data ?? null) as T
}

export function useDesktop(poll: boolean) {
  const [state, setState] = useState<Snapshot>()
  const [error, setError] = useState('')
  const sequence = useRef(0)
  const pending = useRef(false)
  const refresh = useCallback(async (force = false) => {
    if (!poll || (!force && pending.current) || !window.pywebview?.api?.call) return
    const ticket = ++sequence.current
    pending.current = true
    try {
      const snapshot = await call<Snapshot>('state', {})
      if (ticket === sequence.current) setState(snapshot)
    } catch (e) {
      if (ticket === sequence.current) setError(String(e))
    } finally {
      if (ticket === sequence.current) pending.current = false
    }
  }, [poll])

  useEffect(() => {
    const ready = () => void refresh(true)
    ready()
    window.addEventListener('pywebviewready', ready)
    window.addEventListener('focus', ready)
    const timer = window.setInterval(() => void refresh(), state?.busy ? 600 : 1500)
    return () => {
      window.removeEventListener('pywebviewready', ready)
      window.removeEventListener('focus', ready)
      window.clearInterval(timer)
    }
  }, [refresh, state?.busy])

  const act: Act = useCallback(async <T,>(action: string, args: Args = {}) => {
    try {
      const data = await call<T>(action, args)
      if (!['chat', 'collapse', 'quit', 'folder', 'drag', 'editor', 'layout'].includes(action)) await refresh(true)
      return data
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      return undefined
    }
  }, [refresh])

  return { state, act, error, setError }
}

export function formatTime(value?: string | null, date = false) {
  if (!value) return '—'
  const time = new Date(value)
  if (Number.isNaN(time.getTime())) return value
  return time.toLocaleString('ja-JP', {
    ...(date ? { month: 'short', day: 'numeric' } : {}), hour: '2-digit', minute: '2-digit',
  })
}

export function pretty(detail: unknown) {
  return typeof detail === 'string' ? detail : JSON.stringify(detail, null, 2)
}

export const toolLabels: Record<string, string> = {
  list_files: 'ファイル一覧', read_file: 'ファイルの読み取り', search_files: 'ファイル内検索',
  save_report: '調査レポートの保存', edit_file: 'ファイルの編集', command: 'コマンド実行', web_search: 'Web 検索', fetch_page: 'ページの取得',
}

export function toggle<T>(list: T[], item: T) {
  return list.includes(item) ? list.filter(x => x !== item) : [...list, item]
}
