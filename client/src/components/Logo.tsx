export const APP_NAME = 'Tessel'

/**
 * The mark: a 2×2 tessellation with one lit tile. While `active`, the lit tile
 * travels clockwise around the grid; it is the app's only ambient motion and is
 * shown only while a reply is actually being worked on.
 */
export function LogoMark({ size = 24, active = false }: { size?: number; active?: boolean }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" focusable="false" className={active ? 'logo-mark is-active' : 'logo-mark'}>
      <rect className="tile t1" x="2.8" y="2.8" width="8.2" height="8.2" rx="2.4" />
      <rect className="tile t2" x="13" y="2.8" width="8.2" height="8.2" rx="2.4" />
      <rect className="tile t3" x="13" y="13" width="8.2" height="8.2" rx="4.1" />
      <rect className="tile t4" x="2.8" y="13" width="8.2" height="8.2" rx="2.4" />
    </svg>
  )
}

export function Wordmark() {
  return (
    <span className="wordmark">
      <LogoMark size={22} />
      <span>{APP_NAME}</span>
    </span>
  )
}
