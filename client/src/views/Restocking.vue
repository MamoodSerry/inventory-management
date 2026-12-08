<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
      <p class="filters-note">{{ t('restocking.filtersNote') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card budget-card">
        <div class="budget-controls">
          <label class="budget-label" for="budget-slider">{{ t('restocking.budgetSlider') }}</label>
          <input
            id="budget-slider"
            v-model.number="budget"
            type="range"
            min="0"
            :max="maxBudget"
            step="100"
            class="budget-slider"
          />
          <div class="slider-bounds">
            <span>{{ formatUsd(0) }}</span>
            <span>{{ formatUsd(maxBudget) }}</span>
          </div>
        </div>
        <div class="budget-readout">
          <div class="readout-main">
            <div class="readout-label">{{ t('restocking.budget') }}</div>
            <div class="readout-budget">{{ formatUsd(budget) }}</div>
          </div>
          <div class="readout-side">
            <div>
              <div class="readout-label">{{ t('restocking.allocated') }}</div>
              <div class="readout-value allocated">{{ formatUsd(recommendation.total) }}</div>
            </div>
            <div>
              <div class="readout-label">{{ t('restocking.remaining') }}</div>
              <div class="readout-value">{{ formatUsd(recommendation.remaining) }}</div>
            </div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendations') }}</h3>
        </div>

        <div v-if="recommendation.rows.length === 0" class="loading">{{ t('restocking.noShortfall') }}</div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th class="col-check">{{ t('restocking.table.include') }}</th>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.itemName') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.shortfall') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.lineTotal') }}</th>
                <th class="num">{{ t('restocking.table.leadTime') }}</th>
                <th>{{ t('restocking.table.notes') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in recommendation.rows" :key="row.item_sku" :class="{ 'row-excluded': row.excluded }">
                <td class="col-check">
                  <input
                    type="checkbox"
                    :checked="!row.excluded"
                    :aria-label="`${t('restocking.table.include')}: ${row.item_sku}`"
                    @change="toggleExcluded(row.item_sku)"
                  />
                </td>
                <td><strong>{{ row.item_sku }}</strong></td>
                <td>{{ translateProductName(row.item_name) }}</td>
                <td>
                  <span :class="['badge', row.trend]">{{ t(`trends.${row.trend}`) }}</span>
                </td>
                <td class="num">{{ row.shortfall }}</td>
                <td class="num"><strong>{{ row.quantity }}</strong></td>
                <td class="num">{{ formatUsd(row.unit_cost, 2) }}</td>
                <td class="num">{{ formatUsd(row.lineTotal, 2) }}</td>
                <td class="num">{{ row.lead_time_days }}</td>
                <td>
                  <span v-if="row.partial" class="badge warning">{{ t('restocking.partial') }}</span>
                  <span v-else-if="row.unfunded" class="tag-muted">{{ t('restocking.overBudget') }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="order-footer">
          <div class="order-summary">
            <template v-if="fundedRows.length > 0">
              {{ t('restocking.summary', { count: fundedRows.length, days: estimatedDeliveryDays }) }}
            </template>
            <template v-else>{{ t('restocking.summaryEmpty') }}</template>
          </div>
          <button
            type="button"
            class="place-order"
            :disabled="recommendation.total === 0 || submitting || !!confirmation"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placing') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="confirmation" class="confirmation" role="status">
          <strong>{{ t('restocking.orderPlaced', { number: confirmation.order_number }) }}</strong>
          <span>{{ t('restocking.expectedDelivery', { date: formatDate(confirmation.expected_delivery) }) }}</span>
          <router-link to="/orders">{{ t('restocking.viewOrders') }}</router-link>
        </div>
        <div v-if="submitError" class="error" role="alert">{{ submitError }}</div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrencyWithDecimals } from '../utils/currency'
import { recommendRestock, fullRestockCost } from '../utils/restocking'

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, currentLocale, translateProductName } = useI18n()

    const loading = ref(true)
    const error = ref(null)
    const forecasts = ref([])
    const budget = ref(0)
    const excludedSkus = ref(new Set())
    const submitting = ref(false)
    const submitError = ref(null)
    const confirmation = ref(null)

    // Slider top = cost of covering every shortfall, rounded up to $1,000 so
    // the full-coverage point is always reachable with a 100-step slider.
    const maxBudget = computed(() => Math.ceil(fullRestockCost(forecasts.value) / 1000) * 1000)

    const recommendation = computed(() =>
      recommendRestock(forecasts.value, budget.value, excludedSkus.value)
    )

    const fundedRows = computed(() => recommendation.value.rows.filter(r => r.quantity > 0))

    // The order ships when its slowest item is ready, so delivery time is the
    // max lead time, not the sum or average.
    const estimatedDeliveryDays = computed(() =>
      fundedRows.value.reduce((max, r) => Math.max(max, r.lead_time_days), 0)
    )

    // Amounts stay in USD internally; convert only at display time.
    const formatUsd = (amountUsd, decimals = 0) =>
      formatCurrencyWithDecimals(amountUsd, currentCurrency.value, decimals)

    const formatDate = (dateString) => {
      const date = new Date(dateString)
      if (isNaN(date.getTime())) return ''
      return date.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
        year: 'numeric',
        month: 'short',
        day: 'numeric'
      })
    }

    const toggleExcluded = (sku) => {
      // Replace the Set instead of mutating it: a ref only tracks the
      // reference, so in-place add/delete would not re-run the computeds.
      const next = new Set(excludedSkus.value)
      if (next.has(sku)) next.delete(sku)
      else next.add(sku)
      excludedSkus.value = next
    }

    // 422 responses carry detail as an array of { loc, msg } objects, 400
    // carries a plain string; flatten both into one readable message.
    const describeError = (err) => {
      const detail = err?.response?.data?.detail
      if (typeof detail === 'string' && detail) return detail
      if (Array.isArray(detail) && detail.length > 0) {
        return detail
          .map(d => {
            if (typeof d === 'string') return d
            // Drop the leading "body" segment, it means nothing to a user.
            const field = Array.isArray(d.loc) ? d.loc.filter(p => p !== 'body').join('.') : ''
            return field ? `${field}: ${d.msg}` : d.msg
          })
          .join('; ')
      }
      return t('restocking.submitFailed')
    }

    const placeOrder = async () => {
      if (submitting.value || recommendation.value.total === 0) return
      submitting.value = true
      submitError.value = null
      confirmation.value = null
      try {
        const payload = {
          items: fundedRows.value.map(r => ({ sku: r.item_sku, quantity: r.quantity })),
          budget: budget.value
        }
        const created = await api.createRestockingOrder(payload)
        // Reset exclusions BEFORE setting the confirmation: the sync watcher
        // below clears confirmation on any exclusion change, so the reverse
        // order would wipe the message we are about to show.
        excludedSkus.value = new Set()
        confirmation.value = created
      } catch (err) {
        submitError.value = describeError(err)
        console.error('Failed to place restocking order:', err)
      } finally {
        submitting.value = false
      }
    }

    // A budget or row change means the form no longer matches the order just
    // placed: drop the stale confirmation/error, which also re-enables Place
    // Order (disabled while a confirmation is showing, to block duplicates).
    // flush: 'sync' makes the clearing deterministic relative to placeOrder's
    // own exclusion reset, rather than running later and erasing the new message.
    watch([budget, excludedSkus], () => {
      confirmation.value = null
      submitError.value = null
    }, { flush: 'sync' })

    const loadForecasts = async () => {
      try {
        loading.value = true
        error.value = null
        forecasts.value = await api.getDemandForecasts()
        // Start at half the range, snapped to the slider's 100 step.
        budget.value = Math.round(maxBudget.value / 2 / 100) * 100
      } catch (err) {
        error.value = 'Failed to load demand forecasts: ' + err.message
      } finally {
        loading.value = false
      }
    }

    onMounted(loadForecasts)

    return {
      t,
      translateProductName,
      loading,
      error,
      budget,
      maxBudget,
      recommendation,
      fundedRows,
      estimatedDeliveryDays,
      submitting,
      submitError,
      confirmation,
      formatUsd,
      formatDate,
      toggleExcluded,
      placeOrder
    }
  }
}
</script>

<style scoped>
.filters-note {
  margin-top: 0.375rem;
  font-size: 0.813rem;
  font-style: italic;
}

.budget-card {
  display: grid;
  grid-template-columns: minmax(280px, 1fr) minmax(280px, 1fr);
  gap: 2rem;
  align-items: center;
}

.budget-label,
.readout-label {
  display: block;
  color: #64748b;
  font-size: 0.875rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

/* 44px tall so the whole row is a comfortable touch target; the visible
   track and thumb are drawn smaller via the pseudo-elements below. */
.budget-slider {
  -webkit-appearance: none;
  appearance: none;
  display: block;
  width: 100%;
  height: 44px;
  margin: 0.25rem 0;
  background: transparent;
  cursor: pointer;
}

.budget-slider::-webkit-slider-runnable-track {
  height: 8px;
  border-radius: 4px;
  background: #e2e8f0;
}

.budget-slider::-moz-range-track {
  height: 8px;
  border-radius: 4px;
  background: #e2e8f0;
}

.budget-slider::-webkit-slider-thumb {
  -webkit-appearance: none;
  width: 24px;
  height: 24px;
  margin-top: -8px; /* centre the 24px thumb on the 8px track */
  border-radius: 50%;
  background: #2563eb;
  border: 3px solid white;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.35);
}

.budget-slider::-moz-range-thumb {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #2563eb;
  border: 3px solid white;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.35);
}

.budget-slider:focus-visible {
  outline: 2px solid #2563eb;
  outline-offset: 2px;
  border-radius: 6px;
}

.slider-bounds {
  display: flex;
  justify-content: space-between;
  font-size: 0.813rem;
  color: #64748b;
}

.budget-readout {
  display: flex;
  flex-direction: column;
  gap: 1rem;
}

.readout-budget {
  font-size: 2.75rem;
  font-weight: 700;
  color: #0f172a;
  letter-spacing: -0.025em;
  line-height: 1.1;
}

.readout-side {
  display: flex;
  gap: 2rem;
}

.readout-value {
  font-size: 1.5rem;
  font-weight: 700;
  color: #0f172a;
}

.readout-value.allocated {
  color: #059669;
}

th.num,
td.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.col-check {
  width: 64px;
  text-align: center;
}

.col-check input {
  width: 18px;
  height: 18px;
  cursor: pointer;
}

.row-excluded td {
  color: #94a3b8;
  background: #f8fafc;
}

.row-excluded .badge,
.row-excluded strong {
  opacity: 0.5;
}

.tag-muted {
  display: inline-block;
  padding: 0.313rem 0.75rem;
  border-radius: 6px;
  font-size: 0.75rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.025em;
  background: #f1f5f9;
  color: #64748b;
}

.order-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 1rem;
  margin-top: 1rem;
  padding-top: 1rem;
  border-top: 1px solid #e2e8f0;
}

.order-summary {
  color: #334155;
  font-size: 0.938rem;
  font-weight: 500;
}

.place-order {
  min-height: 44px;
  padding: 0 1.5rem;
  border: none;
  border-radius: 8px;
  background: #2563eb;
  color: white;
  font-size: 0.938rem;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.2s ease;
}

.place-order:hover:not(:disabled) {
  background: #1d4ed8;
}

.place-order:disabled {
  background: #cbd5e1;
  color: #64748b;
  cursor: not-allowed;
}

.confirmation {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 1rem;
  margin-top: 1rem;
  padding: 1rem;
  border-radius: 8px;
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  color: #065f46;
  font-size: 0.938rem;
}

.confirmation a {
  margin-left: auto;
  color: #2563eb;
  font-weight: 600;
}

@media (max-width: 800px) {
  .budget-card {
    grid-template-columns: 1fr;
  }
}
</style>
