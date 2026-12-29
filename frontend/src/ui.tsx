import { useEffect, useRef, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { X, type LucideIcon } from 'lucide-react'

export function Mark({ size = 34 }: { size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 52 52" fill="none" aria-hidden="true" className="mark">
    <path d="M9 39C16 39 20 31 24 23C28 15 30 8 37 8C42 8 45 12 45 17C45 26 35 29 25 26C16 23 7 26 7 35C7 40 10 44 15 44C22 44 24 37 28 29C32 21 36 13 43 13" stroke="currentColor" strokeWidth="4.3" strokeLinecap="round"/>
    <path d="M10 10C14 10 17 13 19 17M33 35C35 39 38 42 42 42" stroke="currentColor" strokeWidth="4.3" strokeLinecap="round"/>
    <circle cx="9" cy="10" r="4.3" fill="var(--copper)"/>
  </svg>
}

export function Brand() {
  return <span className="brand"><Mark />Sumiito</span>
}

export function IconButton({ icon: Icon, label, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { icon: LucideIcon; label: string }) {
  return <button type="button" {...props} className={'icon-btn ' + (props.className || '')} aria-label={label} title={label}><Icon size={17} /></button>
}

export function Dialog({ title, close, children, wide = false }: { title: string; close?: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return <dialog ref={ref} className={wide ? 'wide' : ''} aria-label={title}
    onCancel={event => { event.preventDefault(); close?.() }}
    onMouseDown={event => { if (event.target === ref.current) close?.() }}>
    <div className="dialog-inner">
      <header className="dialog-head"><h2>{title}</h2>{close && <IconButton icon={X} label="閉じる" onClick={close} />}</header>
      {children}
    </div>
  </dialog>
}

export function Confirm({ title, children, action, close, confirm }: { title: string; children: ReactNode; action: string; close: () => void; confirm: () => void }) {
  return <Dialog title={title} close={close}>
    <div className="dialog-body">{children}</div>
    <footer className="actions"><button onClick={close}>キャンセル</button><button className="danger" onClick={confirm}>{action}</button></footer>
  </Dialog>
}

export function Switch({ active, label, onClick, disabled }: { active: boolean; label: string; onClick: () => void; disabled?: boolean }) {
  return <button type="button" className="switch" aria-label={label} role="switch" aria-checked={active} onClick={onClick} disabled={disabled}><span /></button>
}
