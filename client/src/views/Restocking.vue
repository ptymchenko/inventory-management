<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card budget-card">
        <div class="budget-row">
          <label for="restock-budget" class="budget-label">{{ t('restocking.budgetLabel') }}</label>
          <output for="restock-budget" class="budget-value">{{ formatCurrency(budget, currentCurrency) }}</output>
        </div>
        <input
          id="restock-budget"
          v-model.number="budget"
          class="budget-slider"
          type="range"
          min="0"
          max="50000"
          step="500"
          :style="{ '--fill': `${(budget / 50000) * 100}%` }"
        />
        <div class="budget-scale">
          <span>{{ formatCurrency(0, currentCurrency) }}</span>
          <span>{{ formatCurrency(50000, currentCurrency) }}</span>
        </div>
        <p class="budget-hint">{{ t('restocking.budgetHint') }}</p>
      </div>

      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.totalSpent') }}</div>
          <div class="stat-value">{{ formatCurrencyWithDecimals(totalSpent, currentCurrency, 2) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.budgetLeft') }}</div>
          <div class="stat-value">{{ formatCurrencyWithDecimals(budgetLeft, currentCurrency, 2) }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendedItems') }} ({{ recommendations.length }})</h3>
          <button
            type="button"
            class="place-order-button"
            :disabled="recommendations.length === 0 || submitting || placedOrder !== null"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placingOrder') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="submitError" class="error" role="alert">{{ submitError }}</div>
        <div v-if="placedOrder" class="success-message" role="status">
          {{ t('restocking.orderPlaced', { orderNumber: placedOrder.order_number }) }}
          <router-link to="/orders" class="orders-link">{{ t('restocking.viewOrders') }}</router-link>
        </div>

        <div v-if="recommendations.length === 0" class="empty-state">
          {{ t('restocking.noRecommendations') }}
        </div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.itemName') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.stock') }}</th>
                <th class="num">{{ t('restocking.table.forecast') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.lineTotal') }}</th>
                <th class="num">{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="rec in recommendations" :key="rec.item_sku">
                <td><strong>{{ rec.item_sku }}</strong></td>
                <td>{{ rec.item_name }}</td>
                <td>
                  <span :class="['badge', rec.trend]">{{ t(`trends.${rec.trend}`) }}</span>
                </td>
                <td class="num">{{ rec.quantity_on_hand }}</td>
                <td class="num">{{ rec.forecasted_demand }}</td>
                <td class="num"><strong>{{ rec.quantity }}</strong></td>
                <td class="num">{{ formatCurrencyWithDecimals(rec.unit_cost, currentCurrency, 2) }}</td>
                <td class="num"><strong>{{ formatCurrencyWithDecimals(rec.line_total, currentCurrency, 2) }}</strong></td>
                <td class="num">{{ rec.lead_time_days }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency, formatCurrencyWithDecimals } from '../utils/currency'

const { t, currentCurrency } = useI18n()

const forecasts = ref([])
const loading = ref(true)
const error = ref(null)

// Budget is always kept in USD; only the display is converted to the current currency.
const budget = ref(10000)

const submitting = ref(false)
const submitError = ref(null)
const placedOrder = ref(null)

const loadForecasts = async () => {
  try {
    loading.value = true
    error.value = null
    forecasts.value = await api.getDemandForecasts()
  } catch (err) {
    error.value = t('restocking.loadError') + ': ' + err.message
    console.error('Load error:', err)
  } finally {
    loading.value = false
  }
}

// Money is summed in whole cents so that float drift cannot make an item
// look affordable on the client but exceed the budget on the server.
const toCents = (amount) => Math.round(amount * 100)

const recommendations = computed(() => {
  const needed = forecasts.value
    .map(f => ({ ...f, shortfall: f.forecasted_demand - f.quantity_on_hand }))
    .filter(f => f.shortfall > 0)

  // Rising-demand items first, then the largest shortfall first.
  needed.sort((a, b) => {
    const aRising = a.trend === 'increasing' ? 0 : 1
    const bRising = b.trend === 'increasing' ? 0 : 1
    if (aRising !== bRising) return aRising - bRising
    return b.shortfall - a.shortfall
  })

  // Greedy pick: an item is bought in full or not at all. If it does not fit the
  // remaining budget we skip it and keep going, because a cheaper item later in
  // the list may still fit.
  let remainingCents = toCents(budget.value)
  const picked = []
  for (const f of needed) {
    const lineCents = toCents(f.shortfall * f.unit_cost)
    if (lineCents <= remainingCents) {
      remainingCents -= lineCents
      picked.push({
        item_sku: f.item_sku,
        item_name: f.item_name,
        trend: f.trend,
        quantity_on_hand: f.quantity_on_hand,
        forecasted_demand: f.forecasted_demand,
        quantity: f.shortfall,
        unit_cost: f.unit_cost,
        line_total: lineCents / 100,
        lead_time_days: f.lead_time_days
      })
    }
  }
  return picked
})

const totalSpent = computed(() =>
  recommendations.value.reduce((sum, r) => sum + toCents(r.line_total), 0) / 100
)

const budgetLeft = computed(() => (toCents(budget.value) - toCents(totalSpent.value)) / 100)

const placeOrder = async () => {
  // A placed order blocks a second click: stock data does not change after submit,
  // so the same list would create a duplicate order.
  if (recommendations.value.length === 0 || submitting.value || placedOrder.value) return
  try {
    submitting.value = true
    submitError.value = null
    placedOrder.value = null
    placedOrder.value = await api.createRestockOrder({
      budget: budget.value,
      items: recommendations.value.map(r => ({ item_sku: r.item_sku, quantity: r.quantity }))
    })
  } catch (err) {
    // The server explains why it refused the order (for example, over budget).
    // FastAPI sends `detail` as a string for our 400 errors but as an array for 422 validation errors.
    const detail = err.response?.data?.detail
    submitError.value = typeof detail === 'string' ? detail : t('restocking.submitError')
    console.error('Submit error:', err)
  } finally {
    submitting.value = false
  }
}

// A new budget means a new recommendation list, so the old confirmation and error no longer apply.
watch(budget, () => {
  placedOrder.value = null
  submitError.value = null
})

onMounted(loadForecasts)
</script>

<style scoped>
.budget-card {
  padding: 1.25rem 1.5rem;
}

.budget-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 0.75rem;
}

.budget-label {
  font-size: 0.875rem;
  font-weight: 600;
  color: #0f172a;
}

.budget-value {
  font-size: 1.5rem;
  font-weight: 700;
  color: #2563eb;
  letter-spacing: -0.025em;
}

.budget-slider {
  -webkit-appearance: none;
  appearance: none;
  width: 100%;
  height: 6px;
  border-radius: 3px;
  background: linear-gradient(to right, #2563eb var(--fill), #e2e8f0 var(--fill));
  outline: none;
  cursor: pointer;
}

.budget-slider::-webkit-slider-thumb {
  -webkit-appearance: none;
  appearance: none;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: white;
  border: 2px solid #2563eb;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.2);
  transition: transform 0.15s ease;
}

.budget-slider::-moz-range-thumb {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: white;
  border: 2px solid #2563eb;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.2);
}

.budget-slider:hover::-webkit-slider-thumb {
  transform: scale(1.1);
}

.budget-slider:focus-visible {
  outline: 2px solid #2563eb;
  outline-offset: 4px;
}

.budget-scale {
  display: flex;
  justify-content: space-between;
  margin-top: 0.5rem;
  font-size: 0.75rem;
  color: #64748b;
}

.budget-hint {
  margin-top: 0.75rem;
  font-size: 0.813rem;
  color: #64748b;
}

.num {
  text-align: right;
}

.empty-state {
  padding: 2rem 1rem;
  text-align: center;
  color: #64748b;
  font-size: 0.938rem;
}

.success-message {
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  color: #065f46;
  padding: 0.875rem 1rem;
  border-radius: 8px;
  margin-bottom: 1rem;
  font-size: 0.938rem;
}

.orders-link {
  margin-left: 0.5rem;
  color: #2563eb;
  font-weight: 600;
}

/* Same look as .po-button.create in Dashboard.vue */
.place-order-button {
  padding: 0.5rem 1rem;
  border: none;
  border-radius: 6px;
  font-size: 0.813rem;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s ease;
  white-space: nowrap;
  background: #3b82f6;
  color: white;
}

.place-order-button:hover:not(:disabled) {
  background: #2563eb;
  transform: translateY(-1px);
  box-shadow: 0 2px 4px rgba(59, 130, 246, 0.3);
}

.place-order-button:disabled {
  background: #cbd5e1;
  color: #64748b;
  cursor: not-allowed;
}
</style>
