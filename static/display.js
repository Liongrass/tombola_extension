// Venue display: the current pot and tickets sold, updated live.
// Read-only; open it full-screen on a TV or monitor at the event.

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
      tombola: TOMBOLA,
      socketRetry: 1000,
      wakeLock: null
    }
  },
  computed: {
    soldLine() {
      const n = this.tombola.tickets_sold
      return `${n} ${n === 1 ? 'ticket' : 'tickets'} sold`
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
      try {
        const {data} = await LNbits.api.request(
          'GET',
          `/tombola/api/v1/tombolas/${this.tombola.id}/public`
        )
        this.tombola = data
      } catch (error) {
        console.warn('tombola display: refresh failed', error)
      }
    },
    connect() {
      // Every paid sale and status change is announced on this channel.
      try {
        const ws = new WebSocket(wsUrl(this.tombola.id))
        ws.onopen = () => {
          this.socketRetry = 1000
          this.refresh()
        }
        ws.onmessage = event => {
          let message
          try {
            message = JSON.parse(event.data)
          } catch {
            return
          }
          if (message?.type !== 'tombola_status') return
          ;['tickets_sold', 'total_amount'].forEach(key => {
            if (message[key] !== undefined) this.tombola[key] = message[key]
          })
        }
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
        this.wakeLock = await navigator.wakeLock.request('screen')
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
