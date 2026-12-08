<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div v-if="confirmation" class="confirmation" role="status">
        <strong>{{ t('restocking.confirmationTitle') }}</strong>
        <span>
          {{ t('restocking.confirmationText', {
            orderNumber: confirmation.order_number,
            date: formatDate(confirmation.expected_delivery)
          }) }}
        </span>
        <router-link to="/orders" class="confirmation-link">{{ t('restocking.viewOrders') }}</router-link>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.budget') }}</h3>
          <span class="budget-max">{{ t('restocking.budgetMax', { amount: formatMoney(maxBudget) }) }}</span>
        </div>
        <div class="budget-controls">
          <input
            v-model.number="budgetSlider"
            type="range"
            min="0"
            :max="maxBudget"
            step="100"
            class="budget-slider"
            :aria-label="t('restocking.budget')"
            :disabled="maxBudget === 0"
          />
          <div class="budget-input-wrap">
            <span class="currency">{{ currencySymbol }}</span>
            <input
              :value="budget"
              type="number"
              min="0"
              :max="maxBudget"
              step="1"
              class="budget-input"
              :aria-label="t('restocking.budgetInput')"
              @change="onBudgetInput"
            />
          </div>
        </div>

        <div class="summary-grid">
          <div class="summary-item">
            <div class="stat-label">{{ t('restocking.selectedTotal') }}</div>
            <div class="summary-value">{{ formatMoney(selectedTotal) }}</div>
          </div>
          <div class="summary-item">
            <div class="stat-label">{{ t('restocking.remainingBudget') }}</div>
            <div :class="['summary-value', { negative: remaining < 0 }]">{{ formatMoney(remaining) }}</div>
          </div>
          <div class="summary-item">
            <div class="stat-label">{{ t('restocking.selectedCount') }}</div>
            <div class="summary-value">{{ validSelectedRows.length }}</div>
          </div>
        </div>

        <div v-if="overBudget" class="error" role="alert">
          {{ t('restocking.overBudget', { amount: formatMoney(-remaining) }) }}
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommended') }} ({{ rows.length }})</h3>
          <button
            type="button"
            class="place-order-btn"
            :disabled="!canPlaceOrder"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placing') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="hasInvalidSelection" class="error" role="alert">{{ t('restocking.invalidQuantity') }}</div>
        <div v-if="submitError" class="error" role="alert">{{ submitError }}</div>

        <div v-if="rows.length === 0" class="empty-state">{{ t('restocking.noCandidates') }}</div>
        <template v-else>
          <div v-if="selectedRows.length === 0" class="empty-state">{{ t('restocking.noneFit') }}</div>
          <div class="table-container">
            <table>
              <thead>
                <tr>
                  <th>{{ t('restocking.table.select') }}</th>
                  <th>{{ t('restocking.table.sku') }}</th>
                  <th>{{ t('restocking.table.itemName') }}</th>
                  <th>{{ t('restocking.table.trend') }}</th>
                  <th class="num">{{ t('restocking.table.gap') }}</th>
                  <th class="num">{{ t('restocking.table.unitCost') }}</th>
                  <th class="num">{{ t('restocking.table.leadTime') }}</th>
                  <th class="num">{{ t('restocking.table.quantity') }}</th>
                  <th class="num">{{ t('restocking.table.lineTotal') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in rows" :key="row.sku" :class="{ dimmed: !row.selected }">
                  <td><input v-model="row.selected" type="checkbox" :aria-label="row.sku" /></td>
                  <td><strong>{{ row.sku }}</strong></td>
                  <td>{{ translateProductName(row.name) }}</td>
                  <td>
                    <span :class="['badge', row.trend]">{{ t(`trends.${row.trend}`) }}</span>
                  </td>
                  <td class="num">{{ row.gap }}</td>
                  <td class="num">{{ formatMoney(row.unitCost) }}</td>
                  <td class="num">{{ row.leadTime }}</td>
                  <td class="num">
                    <input
                      v-model.number="row.quantity"
                      type="number"
                      min="0"
                      step="1"
                      :class="['qty-input', { invalid: row.selected && !isValidQty(row.quantity) }]"
                      :aria-label="`${row.sku} ${t('restocking.table.quantity')}`"
                    />
                  </td>
                  <td class="num"><strong>{{ formatMoney(lineTotal(row)) }}</strong></td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, currentLocale, translateProductName } = useI18n()

    const currencySymbol = computed(() => (currentCurrency.value === 'JPY' ? '¥' : '$'))

    const loading = ref(true)
    const error = ref(null)
    const submitting = ref(false)
    const submitError = ref(null)
    const confirmation = ref(null)
    const forecasts = ref([])
    const budget = ref(0)
    const rows = ref([])

    const TREND_RANK = { increasing: 0, stable: 1, decreasing: 2 }

    // Candidates: forecasted demand above current demand, ordered by priority
    // (increasing trend first, then larger gap first).
    const candidates = computed(() => {
      return forecasts.value
        .map(f => ({
          sku: f.item_sku,
          name: f.item_name,
          trend: f.trend,
          gap: Math.max(0, f.forecasted_demand - f.current_demand),
          unitCost: f.unit_cost,
          leadTime: f.lead_time_days
        }))
        .filter(c => c.gap > 0 && c.unitCost > 0)
        .sort((a, b) => {
          const aInc = a.trend === 'increasing' ? 0 : 1
          const bInc = b.trend === 'increasing' ? 0 : 1
          if (aInc !== bInc) return aInc - bInc
          if (b.gap !== a.gap) return b.gap - a.gap
          return (TREND_RANK[a.trend] ?? 3) - (TREND_RANK[b.trend] ?? 3)
        })
    })

    const maxBudget = computed(() =>
      Math.ceil(candidates.value.reduce((sum, c) => sum + c.gap * c.unitCost, 0))
    )

    const clampBudget = (value) => {
      const n = Number(value)
      if (!Number.isFinite(n)) return 0
      return Math.min(Math.max(0, Math.round(n)), maxBudget.value)
    }

    // Slider and number input share `budget`; the slider setter clamps.
    const budgetSlider = computed({
      get: () => budget.value,
      set: (v) => { budget.value = clampBudget(v) }
    })

    // Applied on change (blur/Enter), not per keystroke, so typing isn't rewritten mid-edit.
    const onBudgetInput = (event) => {
      const raw = event.target.value
      budget.value = raw === '' ? 0 : clampBudget(raw)
      // Write back explicitly: if the clamped value equals the old one Vue won't patch the DOM
      event.target.value = budget.value
    }

    // Greedy fill in priority order: each item takes min(gap, what still fits).
    // The item that crosses the budget gets a partial quantity; items that
    // cannot afford even one unit get 0 and start unselected.
    // Math is done in integer cents so float error never drops an affordable unit.
    const toCents = (amount) => Math.round(amount * 100)
    const recommend = () => {
      let remainingCents = toCents(budget.value)
      rows.value = candidates.value.map(c => {
        const unitCents = toCents(c.unitCost)
        const affordable = Math.floor(remainingCents / unitCents)
        const quantity = Math.max(0, Math.min(c.gap, affordable))
        remainingCents -= quantity * unitCents
        return { ...c, quantity, selected: quantity > 0 }
      })
    }

    // Budget changes reset any manual edits to the table.
    watch(budget, recommend)
    watch(candidates, () => {
      budget.value = clampBudget(Math.round(maxBudget.value * 0.5 / 100) * 100)
      recommend()
    })

    const isValidQty = (q) => Number.isInteger(q) && q > 0
    // Each line is rounded to cents individually, matching the server, then summed.
    const lineCents = (row) => (Number.isFinite(row.quantity) ? Math.round(row.quantity * row.unitCost * 100) : 0)
    const lineTotal = (row) => lineCents(row) / 100

    const selectedRows = computed(() => rows.value.filter(r => r.selected))
    // Selected rows with a usable quantity; invalid rows are not counted
    const validSelectedRows = computed(() => selectedRows.value.filter(r => isValidQty(r.quantity)))
    const hasInvalidSelection = computed(() => selectedRows.value.length > validSelectedRows.value.length)
    const selectedTotalCents = computed(() =>
      selectedRows.value.reduce((sum, r) => sum + lineCents(r), 0)
    )
    const selectedTotal = computed(() => selectedTotalCents.value / 100)
    const remaining = computed(() => (toCents(budget.value) - selectedTotalCents.value) / 100)
    const overBudget = computed(() => selectedTotalCents.value > toCents(budget.value))

    const canPlaceOrder = computed(() =>
      !submitting.value &&
      selectedRows.value.length > 0 &&
      !hasInvalidSelection.value &&
      !overBudget.value
    )

    // Keep cents: unit costs such as 12.50 or 8.90 would be misleading if rounded to whole units
    const formatMoney = (value) => `${currencySymbol.value}${Number(value).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

    const formatDate = (dateString) => {
      const d = new Date(dateString)
      if (isNaN(d.getTime())) return ''
      return d.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
        year: 'numeric', month: 'short', day: 'numeric'
      })
    }

    const loadForecasts = async () => {
      try {
        loading.value = true
        forecasts.value = await api.getDemandForecasts()
      } catch (err) {
        error.value = t('restocking.loadFailed') + err.message
      } finally {
        loading.value = false
      }
    }

    const placeOrder = async () => {
      if (!canPlaceOrder.value) return
      submitting.value = true
      submitError.value = null
      confirmation.value = null
      try {
        confirmation.value = await api.createRestockOrder({
          budget: budget.value,
          items: selectedRows.value.map(r => ({ sku: r.sku, quantity: r.quantity }))
        })
        // Reset the table so the same selection can't be resubmitted by a second click
        recommend()
      } catch (err) {
        submitError.value = err.response?.data?.detail || t('restocking.orderFailed')
        if (typeof submitError.value !== 'string') {
          submitError.value = t('restocking.orderFailed')
        }
      } finally {
        submitting.value = false
      }
    }

    onMounted(loadForecasts)

    return {
      t, translateProductName, currencySymbol,
      loading, error, submitting, submitError, confirmation,
      budget, budgetSlider, maxBudget, onBudgetInput,
      rows, selectedRows, validSelectedRows, hasInvalidSelection, selectedTotal, remaining, overBudget, canPlaceOrder,
      isValidQty, lineTotal, formatMoney, formatDate, placeOrder
    }
  }
}
</script>

<style scoped>
.budget-max {
  color: #64748b;
  font-size: 0.875rem;
}

.budget-controls {
  display: flex;
  align-items: center;
  gap: 1.5rem;
  margin-bottom: 1.25rem;
}

.budget-slider {
  flex: 1;
  accent-color: #2563eb;
}

.budget-input-wrap {
  display: flex;
  align-items: center;
  gap: 0.375rem;
}

.currency {
  color: #64748b;
  font-weight: 600;
}

.budget-input,
.qty-input {
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  padding: 0.375rem 0.5rem;
  font-size: 0.875rem;
  color: #0f172a;
  text-align: right;
}

.budget-input {
  width: 140px;
}

.qty-input {
  width: 90px;
}

.qty-input.invalid {
  border-color: #dc2626;
  background: #fef2f2;
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 1rem;
}

.summary-item {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 0.875rem 1rem;
}

.summary-item .stat-label {
  margin-bottom: 0.25rem;
}

.summary-value {
  font-size: 1.5rem;
  font-weight: 700;
  color: #0f172a;
}

.summary-value.negative {
  color: #dc2626;
}

.summary-grid + .error {
  margin-bottom: 0;
}

.num {
  text-align: right;
}

tr.dimmed td {
  color: #94a3b8;
}

.place-order-btn {
  background: #2563eb;
  color: white;
  border: none;
  border-radius: 6px;
  padding: 0.5rem 1.25rem;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
}

.place-order-btn:hover:not(:disabled) {
  background: #1d4ed8;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  color: #64748b;
  cursor: not-allowed;
}

.empty-state {
  text-align: center;
  padding: 1.5rem;
  color: #64748b;
  font-size: 0.938rem;
}

.confirmation {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.75rem;
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  color: #065f46;
  padding: 1rem;
  border-radius: 8px;
  margin-bottom: 1.25rem;
  font-size: 0.938rem;
}

.confirmation-link {
  color: #2563eb;
  font-weight: 600;
  margin-left: auto;
}
</style>
