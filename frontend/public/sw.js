/*
  Neural Log's service worker. Two jobs, and deliberately no others:

  - show a Pulse note that arrived by Web Push;
  - open (or focus) the app when that notification is tapped.

  No fetch handler and no cache. Personal data is never stored here, and the
  app behaves exactly as it does without the worker: online, from the server.
*/

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()))

self.addEventListener('push', (event) => {
  let note = {}
  try {
    note = event.data ? event.data.json() : {}
  } catch {
    note = { body: event.data ? event.data.text() : '' }
  }
  const url = typeof note.url === 'string' && note.url.startsWith('/') ? note.url : '/'
  event.waitUntil(
    self.registration.showNotification(note.title || 'Pulse', {
      body: note.body || '',
      tag: note.tag || 'pulse',
      icon: '/logo-192.png',
      badge: '/favicon-32.png',
      data: { url },
    }),
  )
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const url = (event.notification.data && event.notification.data.url) || '/'
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
    for (const client of windows) {
      if (new URL(client.url).origin === self.location.origin && 'focus' in client) {
        await client.focus()
        if ('navigate' in client) await client.navigate(url)
        return
      }
    }
    await self.clients.openWindow(url)
  })())
})
