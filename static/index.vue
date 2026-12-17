<template id="page-tombola">
  <div class="row q-col-gutter-md">
    <div class="col-12 col-md-8 q-gutter-y-md">
      <q-card>
        <q-card-section>
          <q-btn unelevated color="primary" @click="openCreateDialog">
            New tombola
          </q-btn>
        </q-card-section>
      </q-card>

      <q-card>
        <q-card-section>
          <h5 class="text-subtitle1 q-my-none q-mb-md">Tombolas</h5>
          <q-table
            dense
            flat
            :rows="tombolas"
            :columns="columns"
            row-key="id"
            :loading="loading"
            no-data-label="No tombolas yet"
            v-model:pagination="pagination"
          >
            <template v-slot:header="props">
              <q-tr :props="props">
                <q-th auto-width></q-th>
                <q-th v-for="col in props.cols" :key="col.name" :props="props">
                  <span v-text="col.label"></span>
                </q-th>
              </q-tr>
            </template>
            <template v-slot:body="props">
              <q-tr :props="props">
                <q-td auto-width>
                  <q-btn
                    dense
                    size="xs"
                    icon="qr_code"
                    :color="$q.dark.isActive ? 'grey-7' : 'grey-5'"
                    @click="openShareDialog(props.row)"
                  >
                    <q-tooltip>Open on a device / pair the wrapper</q-tooltip>
                  </q-btn>
                  <q-btn
                    dense
                    size="xs"
                    icon="tv"
                    :color="$q.dark.isActive ? 'grey-7' : 'grey-5'"
                    class="q-ml-sm"
                    type="a"
                    v-if="props.row.display_id"
                    :href="'/tombola/display/' + props.row.display_id"
                    target="_blank"
                  >
                    <q-tooltip>Open the venue display (pot and tickets sold)</q-tooltip>
                  </q-btn>
                  <q-btn
                    dense
                    size="xs"
                    icon="casino"
                    :color="$q.dark.isActive ? 'grey-7' : 'grey-5'"
                    class="q-ml-sm"
                    @click="openDetails(props.row)"
                  >
                    <q-tooltip>Sales, conclude &amp; draw</q-tooltip>
                  </q-btn>
                  <q-btn
                    dense
                    size="xs"
                    icon="edit"
                    :color="$q.dark.isActive ? 'grey-7' : 'grey-5'"
                    class="q-ml-sm"
                    :disable="props.row.status === 'drawn'"
                    @click="openEditDialog(props.row)"
                  >
                    <q-tooltip>Edit</q-tooltip>
                  </q-btn>
                  <q-btn
                    flat
                    dense
                    size="xs"
                    icon="cancel"
                    color="pink"
                    class="q-ml-sm"
                    @click="deleteTombola(props.row)"
                  >
                    <q-tooltip>Delete</q-tooltip>
                  </q-btn>
                </q-td>
                <q-td v-for="col in props.cols" :key="col.name" :props="props">
                  <q-badge
                    v-if="col.name === 'status'"
                    :color="statusColor(props.row.status)"
                    v-text="statusLabel(props.row.status)"
                  ></q-badge>
                  <span v-else v-text="col.value"></span>
                </q-td>
              </q-tr>
            </template>
          </q-table>
        </q-card-section>
      </q-card>
    </div>

    <div class="col-12 col-md-4 q-gutter-y-md">
      <q-card>
        <q-card-section>
          <h6 class="text-subtitle1 q-my-none">Tombola: 50/50 raffle</h6>
        </q-card-section>
        <q-separator></q-separator>
        <q-card-section class="text-body2">
          <ol class="q-pl-md q-my-none">
            <li>
              Create a tombola. Pick the organizer wallet and the prize-pot
              wallet, the ticket price, and how many tickets can be bought at
              once.
            </li>
            <li>
              Every sale is split: the pot share (50% by default) moves to the
              pot wallet as soon as the payment settles.
            </li>
            <li>
              Open the device link (QR icon) on the selling device, or pair the
              TPoS wrapper app for card payments and ticket printing.
            </li>
            <li>
              When sales end, <b>conclude</b> the tombola: the device stops
              selling. Then <b>draw</b> the winning ticket.
            </li>
          </ol>
          <p class="text-caption q-mt-md q-mb-none">
            Card sales land in full in the organizer fiat wallet. LNbits fiat
            wallets can't send, so the pot fiat wallet gets a matching
            ("mirrored") credit for its share instead.
          </p>
        </q-card-section>
      </q-card>
    </div>

    <!-- create / edit -->
    <q-dialog v-model="formDialog.show" position="top">
      <q-card class="q-pa-lg lnbits__dialog-card" style="min-width: 420px">
        <q-form @submit="saveTombola" class="q-gutter-md">
          <q-input
            filled
            dense
            v-model.trim="formDialog.data.name"
            label="Name *"
          ></q-input>
          <q-input
            filled
            dense
            autogrow
            v-model.trim="formDialog.data.description"
            label="Description"
            hint="Shown on the selling screen, e.g. the cause the raffle supports"
          ></q-input>
          <q-input
            filled
            dense
            autogrow
            v-model.trim="formDialog.data.print_comment"
            label="Printout comment"
            hint="Printed below the ticket codes, e.g. 'Draw at 9pm. Good luck!'"
            maxlength="500"
          ></q-input>
          <q-select
            filled
            dense
            emit-value
            map-options
            v-model="formDialog.data.wallet"
            :options="lightningWalletOptions"
            label="Organizer wallet *"
            hint="Receives ticket payments and keeps the organizer's share"
          ></q-select>
          <q-select
            filled
            dense
            emit-value
            map-options
            v-model="formDialog.data.pot_wallet"
            :options="lightningWalletOptions"
            label="Prize pot wallet *"
            hint="Receives the pot share of every sale"
          ></q-select>
          <div>
            <div class="text-caption">
              Pot share:
              <b v-text="formDialog.data.pot_percent + '%'"></b>
              to the winner,
              <b v-text="100 - formDialog.data.pot_percent + '%'"></b>
              to the organizer
            </div>
            <q-slider
              v-model="formDialog.data.pot_percent"
              :min="0"
              :max="100"
              :step="1"
              label
              :label-value="formDialog.data.pot_percent + '%'"
            ></q-slider>
          </div>
          <div class="row q-col-gutter-sm">
            <div class="col-6">
              <q-select
                filled
                dense
                v-model="formDialog.data.currency"
                :options="currencyOptions"
                label="Currency *"
                @update:model-value="onCurrencyChange"
              ></q-select>
            </div>
            <div class="col-6">
              <q-input
                filled
                dense
                type="number"
                :step="formDialog.data.currency === 'sats' ? 1 : 0.01"
                min="0"
                v-model.number="formDialog.data.ticket_price"
                label="Ticket price *"
              ></q-input>
            </div>
          </div>

          <div>
            <div class="text-caption q-mb-xs">Tickets per sale</div>
            <q-btn-toggle
              v-model="formDialog.data.quantity_mode"
              spread
              no-caps
              unelevated
              toggle-color="primary"
              :options="[
                {label: 'Any number from min to max', value: 'range'},
                {label: 'Fixed bundles', value: 'list'}
              ]"
            ></q-btn-toggle>
          </div>
          <div class="row q-col-gutter-sm" v-if="formDialog.data.quantity_mode === 'range'">
            <div class="col-6">
              <q-input
                filled
                dense
                type="number"
                min="1"
                v-model.number="formDialog.data.min_tickets"
                label="Minimum"
              ></q-input>
            </div>
            <div class="col-6">
              <q-input
                filled
                dense
                type="number"
                min="1"
                v-model.number="formDialog.data.max_tickets"
                label="Maximum"
              ></q-input>
            </div>
          </div>
          <q-input
            v-else
            filled
            dense
            v-model="formDialog.optionsText"
            label="Bundles *"
            hint="Comma-separated, e.g. 1, 5, 10"
          ></q-input>

          <q-expansion-item
            dense
            expand-separator
            icon="credit_card"
            label="Card payments"
            caption="Accept fiat via your LNbits fiat provider"
            :default-opened="!!formDialog.data.fiat_provider"
            v-if="formDialog.data.currency !== 'sats'"
          >
            <div class="q-pt-md q-gutter-y-md">
              <p
                v-if="!(g.user.fiat_providers || []).length"
                class="text-caption q-mb-none"
              >
                No fiat provider is enabled for your account. Ask your LNbits
                admin to configure one (e.g. Stripe).
              </p>
              <template v-else>
                <q-select
                  filled
                  dense
                  clearable
                  v-model="formDialog.data.fiat_provider"
                  :options="g.user.fiat_providers"
                  label="Fiat provider"
                ></q-select>
                <template v-if="formDialog.data.fiat_provider">
                  <q-checkbox
                    v-if="formDialog.data.fiat_provider === 'stripe'"
                    v-model="formDialog.data.stripe_card_payments"
                    label="Tap-to-pay card payments (TPoS wrapper)"
                  ></q-checkbox>
                  <template v-if="fiatWalletOptions.length >= 2">
                    <q-select
                      filled
                      dense
                      emit-value
                      map-options
                      v-model="formDialog.data.fiat_wallet_id"
                      :options="fiatWalletOptions"
                      :label="'Organizer fiat wallet (' + formDialog.data.currency + ') *'"
                      hint="Records every card payment in full"
                    ></q-select>
                    <q-select
                      filled
                      dense
                      emit-value
                      map-options
                      v-model="formDialog.data.fiat_pot_wallet_id"
                      :options="fiatWalletOptions"
                      :label="'Pot fiat wallet (' + formDialog.data.currency + ') *'"
                      hint="Gets a mirrored credit for the pot share of each card sale"
                    ></q-select>
                  </template>
                  <p v-else class="text-caption q-mb-none">
                    Card payments need two fiat wallets in
                    <b v-text="formDialog.data.currency"></b>.
                    <a href="/wallets" target="_blank" rel="noopener">
                      Create them in Wallets</a
                    >, then
                    <q-btn
                      flat
                      dense
                      no-caps
                      size="sm"
                      label="refresh"
                      @click="refreshWallets"
                    ></q-btn>
                  </p>
                </template>
              </template>
            </div>
          </q-expansion-item>

          <div class="row q-mt-lg">
            <q-btn
              unelevated
              color="primary"
              type="submit"
              :disable="!formValid"
              :label="formDialog.data.id ? 'Save' : 'Create tombola'"
            ></q-btn>
            <q-btn v-close-popup flat color="grey" class="q-ml-auto"
              >Cancel</q-btn
            >
          </div>
        </q-form>
      </q-card>
    </q-dialog>

    <!-- device link / wrapper pairing -->
    <q-dialog v-model="shareDialog.show" position="top">
      <q-card class="q-pa-lg q-pt-xl lnbits__dialog-card">
        <lnbits-qrcode
          v-if="shareUrl"
          :value="shareUrl"
          :show-buttons="false"
        ></lnbits-qrcode>
        <div class="text-center q-mt-md">
          <strong v-text="shareDialog.data.name"></strong>
          <div class="text-caption" style="word-break: break-all">
            <a :href="shareUrl" target="_blank" v-text="shareUrl"></a>
          </div>
        </div>
        <q-toggle
          class="q-mt-md"
          v-model="shareDialog.useWrapper"
          label="Pair with the TPoS wrapper Android app"
        ></q-toggle>
        <div v-if="shareDialog.useWrapper" class="q-gutter-y-md">
          <p class="text-caption q-mb-none">
            Scan this code from the wrapper app. Tickets print on the wrapper's
            receipt printer. Note: the wrapper app must accept
            <code>/tombola/</code> pairing links (current releases only accept
            TPoS links).
          </p>
          <template v-if="shareDialog.data.stripe_card_payments">
            <q-input
              filled
              dense
              v-model.trim="shareDialog.posLocation"
              label="Stripe Terminal location ID"
              hint="From dashboard.stripe.com/terminal"
            ></q-input>
            <q-btn
              outline
              color="primary"
              :disable="!shareDialog.posLocation"
              :loading="shareDialog.loadingToken"
              @click="generateWrapperToken"
              :label="shareDialog.auth ? 'ACL token added' : 'Generate ACL token'"
              :icon="shareDialog.auth ? 'check' : undefined"
            ></q-btn>
          </template>
        </div>
        <div class="row q-mt-lg">
          <q-btn outline color="grey" @click="copy(shareUrl)">Copy URL</q-btn>
          <q-btn v-close-popup flat color="grey" class="q-ml-auto">Close</q-btn>
        </div>
      </q-card>
    </q-dialog>

    <!-- details: stats, conclude, draw, sales -->
    <q-dialog v-model="details.show" maximized-on-mobile>
      <q-card class="q-pa-lg" style="width: 760px; max-width: 95vw">
        <template v-if="details.tombola">
          <div class="row items-center q-mb-md">
            <div class="col">
              <div class="text-h6" v-text="details.tombola.name"></div>
              <q-badge
                :color="statusColor(details.tombola.status)"
                v-text="statusLabel(details.tombola.status)"
              ></q-badge>
            </div>
            <q-btn v-close-popup flat round icon="close"></q-btn>
          </div>

          <div class="row q-col-gutter-md q-mb-md">
            <div class="col-6 col-sm-3">
              <div class="text-caption">Tickets sold</div>
              <div
                class="text-h6"
                v-text="details.tombola.stats.tickets_sold"
              ></div>
            </div>
            <div class="col-6 col-sm-3">
              <div class="text-caption">Sales</div>
              <div
                class="text-h6"
                v-text="details.tombola.stats.sales_count"
              ></div>
            </div>
            <div class="col-6 col-sm-3">
              <div class="text-caption">Takings</div>
              <div
                class="text-h6"
                v-text="formatAmount(details.tombola.stats.total_amount, details.tombola.currency)"
              ></div>
            </div>
            <div class="col-6 col-sm-3">
              <div class="text-caption">
                Pot (<span v-text="details.tombola.pot_percent"></span>%)
              </div>
              <div
                class="text-h6 text-primary"
                v-text="formatAmount(details.tombola.stats.pot_amount, details.tombola.currency)"
              ></div>
            </div>
          </div>

          <q-banner
            v-if="details.tombola.stats.split_failed_count"
            dense
            class="bg-negative text-white q-mb-md"
          >
            <span v-text="details.tombola.stats.split_failed_count"></span>
            sale(s) could not move their pot share. Retry them from the list
            below.
          </q-banner>
          <q-banner
            v-if="details.tombola.stats.late_count"
            dense
            class="bg-warning q-mb-md"
          >
            <span v-text="details.tombola.stats.late_count"></span>
            payment(s) arrived after the draw. They got no tickets; refund them.
          </q-banner>

          <q-card
            v-if="details.tombola.winner"
            flat
            bordered
            class="q-pa-md q-mb-md text-center"
          >
            <div class="text-caption">Winning ticket</div>
            <div
              class="text-h3 text-weight-bold text-primary"
              style="font-family: monospace; letter-spacing: 0.1em; white-space: pre"
              v-text="formatCode(details.tombola.winner.code)"
            ></div>
            <div class="text-caption q-mt-xs">
              Only the first six characters are announced. Before paying out,
              check that the claimed ticket also shows the last two:
              <b
                style="font-family: monospace"
                v-text="details.tombola.winner.code.slice(6)"
              ></b>
            </div>
            <div class="text-body1 q-mt-sm">
              Wins
              <b
                v-text="formatAmount(details.tombola.stats.pot_amount, details.tombola.currency)"
              ></b>
            </div>
          </q-card>

          <div class="row q-gutter-sm q-mb-lg">
            <q-btn
              v-if="details.tombola.status === 'open'"
              unelevated
              color="warning"
              icon="lock"
              label="Conclude sales"
              @click="concludeTombola"
            ></q-btn>
            <q-btn
              v-if="details.tombola.status === 'closed'"
              outline
              color="grey"
              icon="lock_open"
              label="Reopen sales"
              @click="reopenTombola"
            ></q-btn>
            <q-btn
              v-if="details.tombola.status === 'closed'"
              unelevated
              color="primary"
              icon="casino"
              label="Draw winner"
              :disable="!details.tombola.stats.tickets_sold"
              :loading="details.drawing"
              @click="drawWinner"
            ></q-btn>
            <q-btn
              flat
              color="grey"
              icon="refresh"
              label="Refresh"
              @click="refreshDetails"
            ></q-btn>
          </div>

          <q-input
            dense
            filled
            clearable
            v-model="details.filter"
            label="Find a ticket code"
            class="q-mb-sm"
          >
            <template v-slot:prepend><q-icon name="search"></q-icon></template>
          </q-input>
          <q-table
            dense
            flat
            :rows="filteredSales"
            :columns="saleColumns"
            row-key="id"
            :loading="details.loading"
            no-data-label="No paid sales yet"
            :pagination="{rowsPerPage: 10, sortBy: 'paid_at', descending: true}"
          >
            <template v-slot:body-cell-tickets="props">
              <q-td :props="props" style="white-space: normal">
                <q-chip
                  v-for="code in props.row.tickets"
                  :key="code"
                  dense
                  square
                  :color="isWinner(code) ? 'primary' : undefined"
                  :text-color="isWinner(code) ? 'white' : undefined"
                  style="font-family: monospace; white-space: pre"
                  v-text="formatCode(code)"
                ></q-chip>
                <q-badge
                  v-if="props.row.status === 'late'"
                  color="warning"
                  label="paid after draw: refund"
                ></q-badge>
              </q-td>
            </template>
            <template v-slot:body-cell-split="props">
              <q-td :props="props">
                <q-icon
                  v-if="props.row.split_status === 'done'"
                  name="check"
                  color="positive"
                ></q-icon>
                <template v-else-if="props.row.split_status === 'failed'">
                  <q-btn
                    dense
                    flat
                    size="sm"
                    color="negative"
                    icon="replay"
                    label="Retry"
                    @click="retrySplit(props.row)"
                  >
                    <q-tooltip v-text="props.row.split_error"></q-tooltip>
                  </q-btn>
                </template>
                <span v-else>–</span>
              </q-td>
            </template>
          </q-table>
        </template>
      </q-card>
    </q-dialog>
  </div>
</template>
