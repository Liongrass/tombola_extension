const STATUS_LABELS = {open: 'Selling', closed: 'Concluded', drawn: 'Drawn'}
const STATUS_COLORS = {open: 'positive', closed: 'warning', drawn: 'primary'}

function emptyTombola() {
  return {
    name: '',
    description: '',
    print_comment: '',
    wallet: null,
    pot_wallet: null,
    pot_percent: 50,
    currency: 'sats',
    ticket_price: null,
    quantity_mode: 'range',
    min_tickets: 1,
    max_tickets: 10,
    quantity_options: [],
    fiat_provider: null,
    stripe_card_payments: false,
    fiat_wallet_id: null,
    fiat_pot_wallet_id: null
  }
}

function parseOptions(text) {
  return [
    ...new Set(
      String(text || '')
        .split(/[\s,;]+/)
        .map(v => parseInt(v, 10))
        .filter(v => Number.isInteger(v) && v > 0)
    )
  ].sort((a, b) => a - b)
}

window.PageTombola = {
  template: '#page-tombola',
  data() {
    return {
      tombolas: [],
      loading: false,
      currencyOptions: ['sats'],
      pagination: {rowsPerPage: 10},
      columns: [
        {name: 'name', label: 'Name', align: 'left', field: 'name'},
        {name: 'status', label: 'Status', align: 'left', field: 'status'},
        {
          name: 'price',
          label: 'Ticket',
          align: 'right',
          field: row => this.formatAmount(row.ticket_price, row.currency)
        },
        {
          name: 'sold',
          label: 'Sold',
          align: 'right',
          field: row => row.stats.tickets_sold
        },
        {
          name: 'pot',
          label: 'Pot',
          align: 'right',
          field: row => this.formatAmount(row.stats.pot_amount, row.currency)
        }
      ],
      saleColumns: [
        {
          name: 'paid_at',
          label: 'Paid',
          align: 'left',
          field: 'paid_at',
          sortable: true,
          format: v => (v ? new Date(v).toLocaleString() : '')
        },
        {
          name: 'method',
          label: 'Method',
          align: 'left',
          field: row =>
            row.method === 'fiat'
              ? row.fiat_method === 'terminal'
                ? 'Card (tap)'
                : 'Card (checkout)'
              : 'Lightning'
        },
        {
          name: 'amount',
          label: 'Amount',
          align: 'right',
          field: row => this.formatAmount(row.amount, row.currency)
        },
        {name: 'tickets', label: 'Tickets', align: 'left', field: 'tickets'},
        {name: 'split', label: 'Pot share', align: 'center', field: 'split'}
      ],
      formDialog: {show: false, data: emptyTombola(), optionsText: ''},
      shareDialog: {
        show: false,
        data: {},
        useWrapper: false,
        posLocation: '',
        auth: '',
        loadingToken: false
      },
      details: {
        show: false,
        tombola: null,
        sales: [],
        loading: false,
        drawing: false,
        filter: ''
      }
    }
  },
  computed: {
    lightningWalletOptions() {
      return LNbits.map.walletOptions(
        this.g.user.wallets.filter(w => w.walletType === 'lightning')
      )
    },
    fiatWalletOptions() {
      const currency = (this.formDialog.data.currency || '').toUpperCase()
      return LNbits.map.walletOptions(
        LNbits.map
          .wallets(this.g.user.wallets, 'fiat')
          .filter(w => (w.currency || '').toUpperCase() === currency)
      )
    },
    formValid() {
      const d = this.formDialog.data
      if (!d.name || !d.wallet || !d.pot_wallet || d.wallet === d.pot_wallet)
        return false
      if (!(d.ticket_price > 0) || !d.currency) return false
      if (d.quantity_mode === 'list') {
        if (!parseOptions(this.formDialog.optionsText).length) return false
      } else if (
        !(d.min_tickets >= 1) ||
        !(d.max_tickets >= d.min_tickets)
      ) {
        return false
      }
      if (d.fiat_provider) {
        if (!d.fiat_wallet_id || !d.fiat_pot_wallet_id) return false
        if (d.fiat_wallet_id === d.fiat_pot_wallet_id) return false
      }
      return true
    },
    shareUrl() {
      const t = this.shareDialog.data
      if (!t.id) return ''
      const url = new URL(
        `/tombola/${encodeURIComponent(t.id)}`,
        window.location.origin
      )
      if (this.shareDialog.useWrapper) {
        url.searchParams.set('wrapper', 'true')
        if (this.shareDialog.posLocation && this.shareDialog.auth) {
          url.searchParams.set('pos', this.shareDialog.posLocation)
          url.searchParams.set('auth', this.shareDialog.auth)
        }
      }
      return url.toString()
    },
    filteredSales() {
      const q = (this.details.filter || '').replace(/\s+/g, '').toUpperCase()
      if (!q) return this.details.sales
      return this.details.sales.filter(s => s.tickets.some(c => c.includes(q)))
    }
  },
  methods: {
    statusLabel(status) {
      return STATUS_LABELS[status] || status
    },
    statusColor(status) {
      return STATUS_COLORS[status] || 'grey'
    },
    formatAmount(amount, currency) {
      if (currency === 'sats') {
        return LNbits.utils.formatSat(Math.round(amount || 0)) + ' sats'
      }
      return LNbits.utils.formatCurrency(Number(amount || 0).toFixed(2), currency)
    },
    copy(text) {
      LNbits.utils.copyText(text)
    },
    walletFor(tombola) {
      return this.g.user.wallets.find(w => w.id === tombola.wallet)
    },
    replaceTombola(updated) {
      const i = this.tombolas.findIndex(t => t.id === updated.id)
      if (i === -1) this.tombolas.unshift(updated)
      else this.tombolas.splice(i, 1, updated)
      if (this.details.tombola?.id === updated.id) {
        this.details.tombola = updated
      }
    },
    async getTombolas() {
      const wallet = this.g.user.wallets[0]
      if (!wallet) return
      this.loading = true
      try {
        const {data} = await LNbits.api.request(
          'GET',
          '/tombola/api/v1/tombolas?all_wallets=true',
          wallet.inkey
        )
        this.tombolas = data
      } catch (error) {
        LNbits.utils.notifyApiError(error)
      } finally {
        this.loading = false
      }
    },
    async loadCurrencies() {
      try {
        const {data} = await LNbits.api.request('GET', '/api/v1/currencies')
        this.currencyOptions = ['sats', ...data]
      } catch (error) {
        LNbits.utils.notifyApiError(error)
      }
    },
    refreshWallets() {
      window.location.reload()
    },
    onCurrencyChange() {
      const d = this.formDialog.data
      d.fiat_wallet_id = null
      d.fiat_pot_wallet_id = null
      if (d.currency === 'sats') {
        d.fiat_provider = null
        d.stripe_card_payments = false
      }
    },
    openCreateDialog() {
      const data = emptyTombola()
      const lightning = this.lightningWalletOptions
      data.wallet = lightning[0]?.value || null
      data.pot_wallet = lightning[1]?.value || null
      this.formDialog = {show: true, data, optionsText: '1, 5, 10'}
    },
    openEditDialog(tombola) {
      const data = {...emptyTombola()}
      Object.keys(data).forEach(key => {
        if (tombola[key] !== undefined) data[key] = tombola[key]
      })
      data.id = tombola.id
      this.formDialog = {
        show: true,
        data,
        optionsText: tombola.quantity_options || ''
      }
    },
    async saveTombola() {
      const d = this.formDialog.data
      const wallet = this.g.user.wallets.find(w => w.id === d.wallet)
      if (!wallet) return
      const payload = {
        ...d,
        description: d.description || null,
        print_comment: d.print_comment || null
      }
      delete payload.id
      payload.quantity_options =
        d.quantity_mode === 'list' ? parseOptions(this.formDialog.optionsText) : []
      if (!payload.fiat_provider) {
        payload.fiat_provider = null
        payload.stripe_card_payments = false
        payload.fiat_wallet_id = null
        payload.fiat_pot_wallet_id = null
      }
      try {
        const {data} = d.id
          ? await LNbits.api.request(
              'PUT',
              `/tombola/api/v1/tombolas/${d.id}`,
              // An edit is authorised by the wallet the tombola belongs to now.
              this.walletFor(this.tombolas.find(t => t.id === d.id))?.adminkey,
              payload
            )
          : await LNbits.api.request(
              'POST',
              '/tombola/api/v1/tombolas',
              wallet.adminkey,
              payload
            )
        this.replaceTombola(data)
        this.formDialog.show = false
      } catch (error) {
        LNbits.utils.notifyApiError(error)
      }
    },
    deleteTombola(tombola) {
      LNbits.utils
        .confirmDialog(
          `Delete "${tombola.name}" with all its sales and tickets? Wallet payments are kept.`
        )
        .onOk(async () => {
          try {
            await LNbits.api.request(
              'DELETE',
              `/tombola/api/v1/tombolas/${tombola.id}`,
              this.walletFor(tombola)?.adminkey
            )
            this.tombolas = this.tombolas.filter(t => t.id !== tombola.id)
          } catch (error) {
            LNbits.utils.notifyApiError(error)
          }
        })
    },
    openShareDialog(tombola) {
      this.shareDialog = {
        show: true,
        data: tombola,
        useWrapper: false,
        posLocation: '',
        auth: '',
        loadingToken: false
      }
    },
    async generateWrapperToken() {
      const tombola = this.shareDialog.data
      this.shareDialog.loadingToken = true
      try {
        const {data} = await LNbits.api.request(
          'POST',
          `/tombola/api/v1/tombolas/${tombola.id}/wrapper-token`,
          this.walletFor(tombola)?.adminkey
        )
        this.shareDialog.auth = data.auth
        Quasar.Notify.create({type: 'positive', message: 'ACL token generated.'})
      } catch (error) {
        LNbits.utils.notifyApiError(error)
      } finally {
        this.shareDialog.loadingToken = false
      }
    },
    async openDetails(tombola) {
      this.details = {
        show: true,
        tombola,
        sales: [],
        loading: false,
        drawing: false,
        filter: ''
      }
      await this.refreshDetails()
    },
    async refreshDetails() {
      const tombola = this.details.tombola
      if (!tombola) return
      const key = this.walletFor(tombola)?.inkey
      this.details.loading = true
      try {
        const [t, s] = await Promise.all([
          LNbits.api.request('GET', `/tombola/api/v1/tombolas/${tombola.id}`, key),
          LNbits.api.request(
            'GET',
            `/tombola/api/v1/tombolas/${tombola.id}/sales`,
            key
          )
        ])
        this.replaceTombola(t.data)
        this.details.sales = s.data
      } catch (error) {
        LNbits.utils.notifyApiError(error)
      } finally {
        this.details.loading = false
      }
    },
    async tombolaAction(action) {
      const tombola = this.details.tombola
      const {data} = await LNbits.api.request(
        'POST',
        `/tombola/api/v1/tombolas/${tombola.id}/${action}`,
        this.walletFor(tombola)?.adminkey
      )
      this.replaceTombola(data)
      return data
    },
    concludeTombola() {
      LNbits.utils
        .confirmDialog(
          'Conclude ticket sales? The device will stop selling tickets. You can reopen sales until a winner is drawn.'
        )
        .onOk(async () => {
          try {
            await this.tombolaAction('conclude')
          } catch (error) {
            LNbits.utils.notifyApiError(error)
          }
        })
    },
    async reopenTombola() {
      try {
        await this.tombolaAction('reopen')
      } catch (error) {
        LNbits.utils.notifyApiError(error)
      }
    },
    async drawWinner() {
      await this.refreshDetails()
      const stats = this.details.tombola.stats
      let message = `Draw the winner among ${stats.tickets_sold} ticket(s)? This cannot be undone.`
      if (stats.pending_count) {
        message =
          `${stats.pending_count} payment(s) started in the last 15 minutes are still unpaid. ` +
          'If they are paid after the draw they get no tickets and must be refunded. ' +
          message
      }
      LNbits.utils.confirmDialog(message).onOk(async () => {
        this.details.drawing = true
        try {
          const data = await this.tombolaAction('draw')
          Quasar.Notify.create({
            type: 'positive',
            message: `Winning ticket: ${data.winner?.code}`,
            timeout: 10000
          })
          await this.refreshDetails()
        } catch (error) {
          LNbits.utils.notifyApiError(error)
        } finally {
          this.details.drawing = false
        }
      })
    },
    async retrySplit(sale) {
      const tombola = this.details.tombola
      try {
        await LNbits.api.request(
          'POST',
          `/tombola/api/v1/tombolas/${tombola.id}/sales/${sale.payment_hash}/split`,
          this.walletFor(tombola)?.adminkey
        )
        await this.refreshDetails()
      } catch (error) {
        LNbits.utils.notifyApiError(error)
      }
    },
    formatCode(code) {
      // As printed: the ticket number, a space, the two check characters.
      return `${code.slice(0, 6)} ${code.slice(6)}`.trim()
    },
    isWinner(code) {
      return this.details.tombola?.winner?.code === code
    }
  },
  created() {
    this.loadCurrencies()
    if (this.g.user.wallets?.length) {
      this.getTombolas()
    }
  }
}
