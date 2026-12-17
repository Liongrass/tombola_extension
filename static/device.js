// Public selling screen. Runs in a browser or inside the TPoS wrapper app
// (?wrapper=true), which adds tap-to-pay cards and a receipt printer.

function wsUrl(id) {
  const url = new URL(`/api/v1/ws/${id}`, window.location.origin)
  url.protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return url
}

window.app = Vue.createApp({
  el: '#vue',
  mixins: [window.windowMixin],
  data() {
    const t = TOMBOLA
    return {
      tombola: t,
      quantity:
        t.quantity_mode === 'list'
          ? t.quantity_options[0] || null
          : t.min_tickets,
      wrapperMode:
        new URL(window.location.href).searchParams.get('wrapper') === 'true',
      creating: false,
      methodDialog: false,
      payment: {show: false, data: null, poller: null, socket: null},
      // codes: ticket numbers shown on screen. printCodes: full codes with the
      // check characters, which only the printout carries.
      tickets: {
        show: false,
        codes: [],
        printCodes: [],
        paymentHash: null,
        secret: null,
        printing: false
      },
      statusSocket: null,
      statusRetry: 1000
    }
  },
  computed: {
    tapToPayEnabled() {
      return this.wrapperMode && this.tombola.stripe_card_payments
    },
    hasCardOption() {
      return this.tombola.fiat_enabled
    },
    paymentQr() {
      const data = this.payment.data
      if (!data) return ''
      if (data.method === 'lightning') {
        return 'lightning:' + data.payment_request.toUpperCase()
      }
      return data.payment_request
    },
    sellLabel() {
      const n = this.quantity || 0
      return `Sell ${n} ${n === 1 ? 'ticket' : 'tickets'} · ${this.formatAmount(this.lineTotal(n))}`
    },
    ticketsHeadline() {
      const n = this.tickets.codes.length
      return `${n} ${n === 1 ? 'ticket' : 'tickets'} · good luck!`
    },
    soldLine() {
      const n = this.tombola.tickets_sold
      return `${n} ${n === 1 ? 'ticket' : 'tickets'} sold. Winner takes ${this.tombola.pot_percent}%`
    },
    paymentTitle() {
      const n = this.payment.data?.quantity || 0
      return `${n} ${n === 1 ? 'ticket' : 'tickets'}`
    }
  },
  methods: {
    formatAmount(amount) {
      if (this.tombola.currency === 'sats') return this.formatSats(amount)
      return LNbits.utils.formatCurrency(
        Number(amount || 0).toFixed(2),
        this.tombola.currency
      )
    },
    formatSats(amount) {
      return LNbits.utils.formatSat(Math.round(amount || 0)) + ' sats'
    },
    lineTotal(quantity) {
      const total = this.tombola.ticket_price * (quantity || 0)
      return this.tombola.currency === 'sats'
        ? Math.ceil(Math.round(total * 1e6) / 1e6)
        : Math.round(total * 100) / 100
    },
    step(delta) {
      const next = (this.quantity || 0) + delta
      this.quantity = Math.min(
        this.tombola.max_tickets,
        Math.max(this.tombola.min_tickets, next)
      )
    },
    startSale() {
      if (!this.quantity) return
      if (this.hasCardOption || this.tapToPayEnabled) {
        this.methodDialog = true
      } else {
        this.createSale('lightning')
      }
    },
    chooseMethod(method) {
      this.methodDialog = false
      this.createSale(method)
    },
    async createSale(method) {
      this.creating = true
      try {
        const {data} = await LNbits.api.request(
          'POST',
          `/tombola/api/v1/tombolas/${this.tombola.id}/sales`,
          null,
          {quantity: this.quantity, method}
        )
        this.openPayment(data)
      } catch (error) {
        LNbits.utils.notifyApiError(error)
        this.refreshTombola()
      } finally {
        this.creating = false
      }
    },
    openPayment(data) {
      this.stopPaymentWatch()
      this.payment.data = data
      this.payment.show = true
      const hash = data.payment_hash
      this.payment.poller = setInterval(() => this.checkSale(hash), 2500)
      try {
        const ws = new WebSocket(wsUrl(hash))
        ws.onmessage = () => this.checkSale(hash)
        this.payment.socket = ws
      } catch (err) {
        console.warn('tombola: payment websocket failed', err)
      }
      this.checkSale(hash)
    },
    stopPaymentWatch() {
      if (this.payment.poller) clearInterval(this.payment.poller)
      if (this.payment.socket) this.payment.socket.close()
      this.payment.poller = null
      this.payment.socket = null
    },
    cancelPayment() {
      this.stopPaymentWatch()
      this.payment.show = false
      this.payment.data = null
    },
    async checkSale(hash) {
      if (this.payment.data?.payment_hash !== hash) return
      try {
        const secret = this.payment.data.secret
        const {data} = await LNbits.api.request(
          'GET',
          `/tombola/api/v1/tombolas/${this.tombola.id}/sales/${hash}` +
            `?secret=${encodeURIComponent(secret)}`
        )
        if (this.payment.data?.payment_hash !== hash) return
        if (data.status === 'paid' && data.tickets.length === data.quantity) {
          this.cancelPayment()
          this.showTickets(hash, secret, data)
        } else if (data.status === 'late') {
          this.cancelPayment()
          this.$q.dialog({
            title: 'Paid after the draw',
            message:
              'The winner was already drawn, so no tickets were issued. Please ask the organizer for a refund.'
          })
        }
      } catch (error) {
        console.warn('tombola: status check failed', error)
      }
    },
    formatCode(code) {
      // As printed: the ticket number, a space, the two check characters.
      return `${code.slice(0, 6)} ${code.slice(6)}`.trim()
    },
    showTickets(hash, secret, status) {
      this.tickets = {
        show: true,
        codes: status.tickets,
        printCodes: status.codes.map(code => this.formatCode(code)),
        paymentHash: hash,
        secret,
        printing: false
      }
      this.refreshTombola()
      if (this.wrapperMode) this.printTickets()
    },
    async printTickets() {
      if (!this.wrapperMode) {
        await this.$nextTick()
        window.print()
        return
      }
      this.tickets.printing = true
      try {
        await LNbits.api.request(
          'POST',
          `/tombola/api/v1/tombolas/${this.tombola.id}/sales/${this.tickets.paymentHash}/print`,
          null,
          {secret: this.tickets.secret}
        )
      } catch (error) {
        LNbits.utils.notifyApiError(error)
      } finally {
        this.tickets.printing = false
      }
    },
    closeTickets() {
      this.tickets.show = false
      if (this.tombola.quantity_mode === 'range') {
        this.quantity = this.tombola.min_tickets
      }
    },
    applyStatus(update) {
      ;[
        'status',
        'tickets_sold',
        'total_amount',
        'pot_amount',
        'winner_code'
      ].forEach(key => {
        if (update[key] !== undefined) this.tombola[key] = update[key]
      })
    },
    async refreshTombola() {
      try {
        const {data} = await LNbits.api.request(
          'GET',
          `/tombola/api/v1/tombolas/${this.tombola.id}/public`
        )
        const keepQuantity =
          data.quantity_mode === this.tombola.quantity_mode &&
          (data.quantity_mode === 'list'
            ? data.quantity_options.includes(this.quantity)
            : this.quantity >= data.min_tickets &&
              this.quantity <= data.max_tickets)
        this.tombola = data
        if (!keepQuantity) {
          this.quantity =
            data.quantity_mode === 'list'
              ? data.quantity_options[0] || null
              : data.min_tickets
        }
      } catch (error) {
        console.warn('tombola: refresh failed', error)
      }
    },
    connectStatusSocket() {
      // Same channel the wrapper listens on; it ignores our status messages.
      try {
        const ws = new WebSocket(wsUrl(this.tombola.id))
        ws.onopen = () => {
          this.statusRetry = 1000
          this.refreshTombola()
        }
        ws.onmessage = event => {
          let message
          try {
            message = JSON.parse(event.data)
          } catch {
            return
          }
          if (message?.type === 'tombola_status') {
            // Settings may have changed too; reload the full public view.
            this.applyStatus(message)
            this.refreshTombola()
          }
        }
        ws.onclose = () => {
          setTimeout(() => this.connectStatusSocket(), this.statusRetry)
          this.statusRetry = Math.min(this.statusRetry * 2, 30000)
        }
        this.statusSocket = ws
      } catch (err) {
        console.warn('tombola: status websocket failed', err)
      }
    }
  },
  created() {
    this.connectStatusSocket()
    // Safety net if the websocket is blocked by a proxy.
    setInterval(() => this.refreshTombola(), 30000)
  }
})
