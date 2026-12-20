<template>
  <card-wrapper :header-config="headerConfig" half-height>
    <div v-if="total" class="attendance-summary">
      <div class="attendance-bar" role="img" :aria-label="barLabel">
        <span
          v-for="status in statuses"
          :key="status"
          :class="`attendance-bar--${status}`"
          :style="{ width: `${percentage(status)}%` }"
        ></span>
      </div>
      <div class="attendance-totals">
        <div v-for="status in statuses" :key="status" class="attendance-total">
          <strong>{{ results[status] || 0 }}</strong>
          <span class="attendance-type">{{ $t(`attendance.${status}`) }}</span>
          <span
            class="attendance-indicator"
            :class="`attendance-indicator--${status}`"
            aria-hidden="true"
          ></span>
        </div>
      </div>
    </div>
    <empty-state v-else />
  </card-wrapper>
</template>

<script>
import common from '@/_mixins/common.js';
import { personOverviewContextUrl } from '@/_mixins/contextUrls.js';
import { personHeader } from '@/_mixins/altHeaders.js';
import { personOgImage } from '@/_mixins/ogImages.js';
import { personTitle } from '@/_mixins/titles.js';
import EmptyState from '@/_components/EmptyState.vue';

export default {
  name: 'CardPersonSessionAttendance',
  components: { EmptyState },
  mixins: [
    common,
    personHeader,
    personOgImage,
    personOverviewContextUrl,
    personTitle,
  ],
  data() {
    return {
      results: this.$root.$options.contextData.cardData?.data?.results || {},
      statuses: ['present', 'partial', 'absent'],
    };
  },
  computed: {
    total() {
      return this.statuses.reduce(
        (sum, status) => sum + (this.results[status] || 0),
        0,
      );
    },
    barLabel() {
      return this.statuses
        .map(
          (status) =>
            `${this.$t(`attendance.${status}`)}: ${this.results[status] || 0}`,
        )
        .join('; ');
    },
  },
  methods: {
    percentage(status) {
      return this.total ? ((this.results[status] || 0) / this.total) * 100 : 0;
    },
  },
};
</script>

<style lang="scss" scoped>
@use 'parlassets/scss/colors';

.attendance-summary {
  padding-top: 15px;
  text-align: center;
}

.attendance-bar {
  display: flex;
  height: 15px;
  overflow: hidden;
  width: 100%;

  span {
    display: block;
    height: 100%;
  }
}

.attendance-bar--present,
.attendance-indicator--present {
  background: colors.$button-for;
}

.attendance-bar--partial,
.attendance-indicator--partial {
  background: #f2c94c;
}

.attendance-bar--absent,
.attendance-indicator--absent {
  background: colors.$button-against;
}

.attendance-totals {
  display: flex;
  margin-top: 15px;
}

.attendance-total {
  flex: 1;
  font-size: 35px;
  line-height: 40px;

  strong,
  .attendance-type {
    display: block;
  }

  strong {
    font-weight: 400;
  }
}

.attendance-type {
  font-size: 14px;
  line-height: 30px;
  text-transform: uppercase;
}

.attendance-indicator {
  display: block;
  height: 5px;
  margin: 0 auto;
  width: 30px;
}
</style>
