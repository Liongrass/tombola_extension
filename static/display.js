// Venue display: the current pot and tickets sold, updated live, and after the
// draw the winning ticket number (never its check characters).
// Read-only; open it full-screen on a TV or monitor at the event. It knows only
// the display ID, never the selling ID, so showing it reveals nothing that
// could be used to sell, print or listen in on the selling device.

function wsUrl(id) {
  const url = new URL(`/api/v1/ws/${id}`, window.location.origin)
  url.protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return url
}

window.app = Vue.createApp({
  el: '#vue',
  mixins: [window.windowMixin],
  data() {
    return {
      tombola: DISPLAY,
      socketRetry: 1000,
      refreshing: false,
      refreshAgain: false
    }
  },
  computed: {
    potLabel() {
      return this.tombola.status === 'open' ? 'Current pot' : 'Total pot'
    },
    soldLine() {
      const n = this.tombola.tickets_sold
      const sold = `${n} ${n === 1 ? 'ticket' : 'tickets'} sold`
      return this.tombola.status === 'closed' ? `${sold} · Sales closed` : sold
    }
  },
  methods: {
    formatAmount(amount) {
      if (this.tombola.currency === 'sats') {
        return LNbits.utils.formatSat(Math.round(amount || 0)) + ' sats'
      }
      return LNbits.utils.formatCurrency(
        Number(amount || 0).toFixed(2),
        this.tombola.currency
      )
    },
    async refresh() {
      // Coalesce bursts of messages into at most one request in flight.
      if (this.refreshing) {
        this.refreshAgain = true
        return
      }
      this.refreshing = true
      try {
        const {data} = await LNbits.api.request(
          'GET',
          `/tombola/api/v1/display/${this.tombola.display_id}`
        )
        this.tombola = data
      } catch (error) {
        console.warn('tombola display: refresh failed', error)
      } finally {
        this.refreshing = false
        if (this.refreshAgain) {
          this.refreshAgain = false
          this.refresh()
        }
      }
    },
    connect() {
      // Anyone can post to a websocket channel, so a message is only a cue to
      // reload the figures from the API; its content is never displayed.
      try {
        const ws = new WebSocket(wsUrl(this.tombola.display_id))
        ws.onopen = () => {
          this.socketRetry = 1000
          this.refresh()
        }
        ws.onmessage = () => this.refresh()
        ws.onclose = () => {
          setTimeout(() => this.connect(), this.socketRetry)
          this.socketRetry = Math.min(this.socketRetry * 2, 30000)
        }
      } catch (err) {
        console.warn('tombola display: websocket failed', err)
      }
    },
    async keepAwake() {
      // Stop the screen from sleeping while the page is shown (HTTPS only).
      if (!('wakeLock' in navigator) || document.visibilityState !== 'visible') {
        return
      }
      try {
        await navigator.wakeLock.request('screen')
      } catch (err) {
        console.warn('tombola display: wake lock refused', err)
      }
    }
  },
  created() {
    this.connect()
    // Safety net if a proxy blocks the websocket.
    setInterval(() => this.refresh(), 30000)
    this.keepAwake()
    document.addEventListener('visibilitychange', () => this.keepAwake())
  }
})
