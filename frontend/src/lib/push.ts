/**
 * Web Push in the browser: the service worker and the subscription.
 *
 * The worker (public/sw.js) handles only `push` and `notificationclick`. It
 * caches nothing, so the app behaves exactly as it did online; it exists so
 * the app can be installed and so a note can reach a phone.
 */

export type PushSupport =
  | 'supported'
  /** No Push API here. On iPhone that means "not added to the Home Screen yet". */
  | 'unsupported'
  | 'ios-needs-home-screen'

export function isIos(): boolean {
  const ua = navigator.userAgent
  return /iPad|iPhone|iPod/.test(ua) || (ua.includes('Macintosh') && navigator.maxTouchPoints > 1)
}

function isStandalone(): boolean {
  return window.matchMedia?.('(display-mode: standalone)').matches
    || (navigator as Navigator & { standalone?: boolean }).standalone === true
}

export function pushSupport(): PushSupport {
  const hasApi = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window
  if (hasApi) return 'supported'
  return isIos() && !isStandalone() ? 'ios-needs-home-screen' : 'unsupported'
}

/** Registered once at startup in production builds. Never throws. */
export function registerServiceWorker(): void {
  if (!('serviceWorker' in navigator) || !import.meta.env.PROD) return
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {})
  })
}

function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const padded = (base64url + '='.repeat((4 - (base64url.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/')
  const raw = atob(padded)
  const bytes = new Uint8Array(new ArrayBuffer(raw.length))
  for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i)
  return bytes
}

/** Asks permission and subscribes this device. Returns the subscription to send to the server. */
export async function subscribeDevice(publicKey: string): Promise<PushSubscriptionJSON> {
  const permission = await Notification.requestPermission()
  if (permission !== 'granted') throw new Error('Notifications are blocked for this site. Allow them in the browser settings.')
  const registration = (await navigator.serviceWorker.getRegistration('/'))
    ?? (await navigator.serviceWorker.register('/sw.js', { scope: '/' }))
  await navigator.serviceWorker.ready
  const existing = await registration.pushManager.getSubscription()
  const subscription = existing ?? await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: keyBytes(publicKey),
  })
  return subscription.toJSON()
}

/** This device's endpoint, after unsubscribing it locally. */
export async function unsubscribeDevice(): Promise<string | undefined> {
  const registration = await navigator.serviceWorker?.getRegistration('/')
  const subscription = await registration?.pushManager.getSubscription()
  if (!subscription) return undefined
  const endpoint = subscription.endpoint
  await subscription.unsubscribe().catch(() => false)
  return endpoint
}

/** Whether this browser currently holds a push subscription. */
export async function deviceSubscribed(): Promise<boolean> {
  if (pushSupport() !== 'supported') return false
  const registration = await navigator.serviceWorker.getRegistration('/')
  return Boolean(await registration?.pushManager.getSubscription())
}
