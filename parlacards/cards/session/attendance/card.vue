<template>
  <div class="attendance-cards">
    <card-wrapper :header-config="headerConfig" max-height>
      <div v-if="people.length" class="people-grid">
        <div v-for="person in sortedPeople" :key="person.id" class="person-row">
          <div class="grid-item chart-label">
            <a
              v-if="person.slug"
              :href="getPersonLink(person)"
              class="funblue-light-hover"
            >
              {{ person.name }}
            </a>
            <span v-else>{{ person.name }}</span>
          </div>
          <div class="grid-item chart-percent">
            <div class="status-display">
              <span class="status-with-indicator">
                <span class="status-label">{{ labels[person.status] }}</span>
                <span
                  class="status-indicator"
                  :class="`status-${person.status}`"
                  aria-hidden="true"
                ></span>
              </span>
              <button
                v-if="person.status === 'partial' && person.reason"
                type="button"
                class="status-reason"
                :title="person.reason"
                :aria-label="`${person.name}: ${person.reason}`"
              >
                <span
                  class="glyphicon glyphicon-info-sign"
                  aria-hidden="true"
                ></span>
              </button>
            </div>
          </div>
        </div>
      </div>
      <p v-if="!people.length">{{ $t('no-data') }}</p>
    </card-wrapper>
    <card-wrapper :header-config="groupHeaderConfig" max-height>
      <div v-if="groups.length" class="group-attendance">
        <div class="party-grid">
          <template v-for="group in groups" :key="group.name">
            <div class="grid-item chart-label">
              <a
                v-if="group.slug"
                :href="getPartyLink(group)"
                class="funblue-light-hover"
              >
                {{ group.acronym || group.name }}
              </a>
              <span v-else>{{ group.acronym || group.name }}</span>
            </div>
            <div class="grid-item chart-percent">
              {{ groupAttendingCount(group) }} / {{ group.members.length }}
            </div>
            <div class="grid-item chart">
              <div
                class="progress hugebar"
                :title="groupBarLabel(group)"
                :aria-label="groupBarLabel(group)"
              >
                <template v-for="status in statuses" :key="status">
                  <div
                    v-if="group[status]?.length"
                    class="progress-bar"
                    :class="`status-${status}`"
                    :style="{ width: `${groupStatusPercent(group, status)}%` }"
                    role="progressbar"
                    :aria-valuenow="group[status].length"
                    :aria-valuemax="group.members.length"
                    aria-valuemin="0"
                  ></div>
                </template>
              </div>
            </div>
          </template>
        </div>
      </div>
      <p v-else>{{ $t('no-data') }}</p>
    </card-wrapper>
  </div>
</template>

<script>
import common from '@/_mixins/common.js';
import { sessionHeader } from '@/_mixins/altHeaders.js';
import links from '@/_mixins/links.js';

export default {
  name: 'CardSessionAttendance',
  mixins: [common, sessionHeader, links],
  cardInfo: { doubleWidth: true },
  data() {
    const data = this.$root.$options.contextData.cardData?.data || {};
    return {
      people: data.results?.people || [],
      groups: data.results?.groups || [],
      statuses: ['absent', 'partial', 'present', 'unknown'],
      labels: {
        absent: this.$t('attendance.absent'),
        partial: this.$t('attendance.partial'),
        present: this.$t('attendance.present'),
        unknown: this.$t('attendance.unknown'),
      },
    };
  },
  computed: {
    sortedPeople() {
      return this.people.slice().sort((a, b) => {
        const status =
          this.statuses.indexOf(a.status) - this.statuses.indexOf(b.status);
        return status || a.name.localeCompare(b.name, 'sl');
      });
    },
    groupHeaderConfig() {
      return { ...this.headerConfig, title: this.$t('card.groups') };
    },
  },
  methods: {
    groupStatusPercent(group, status) {
      const total = group.members?.length || 0;
      return total ? ((group[status] || []).length / total) * 100 : 0;
    },
    groupAttendingCount(group) {
      return (group.present || []).length + (group.partial || []).length;
    },
    groupBarLabel(group) {
      return `${group.name}: ${this.statuses
        .map(
          (status) => `${this.labels[status]} ${(group[status] || []).length}`,
        )
        .join(
          ', ',
        )}; ${this.$t('attendance.present')} incl. partial: ${this.groupAttendingCount(group)} / ${group.members?.length || 0}`;
    },
  },
};
</script>

<style lang="scss" scoped>
@use 'parlassets/scss/breakpoints';
@use 'parlassets/scss/colors';

$status-colors: (
  absent: colors.$button-against,
  partial: #f2c94c,
  present: colors.$button-for,
  unknown: colors.$font-placeholder,
);
.party-grid {
  display: grid;
  grid-template-columns: auto 60px minmax(50%, 85%);
  gap: 10px;
  align-items: center;

  @include breakpoints.respond-to(mobile) {
    grid-template-columns: 1fr;
    gap: 0;
  }
}
.people-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  column-gap: 24px;
  row-gap: 8px;
  align-items: start;
  margin-bottom: 20px;
}
.person-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  column-gap: 10px;
  align-items: center;

  .chart-label {
    margin-right: 0;
    min-width: 0;
    overflow-wrap: anywhere;
  }

  @include breakpoints.respond-to(mobile) {
    column-gap: 8px;
  }
}
@include breakpoints.respond-to(mobile) {
  .people-grid {
    grid-template-columns: 1fr;
    row-gap: 8px;
  }
}
.grid-item {
  font-family: Roboto, sans-serif;
  font-size: 18px;
  line-height: 1.1;

  @include breakpoints.respond-to(mobile) {
    font-size: 14px;
    line-height: 1.3;
  }
}
.chart-label {
  font-weight: 300;
  margin-right: 20px;

  @include breakpoints.respond-to(mobile) {
    margin-right: 0;
  }
}
.chart-percent {
  font-weight: 500;
  text-align: center;
}
@each $status, $color in $status-colors {
  .status-indicator.status-#{$status},
  .progress-bar.status-#{$status} {
    background: $color;
  }
}
.status-indicator {
  width: 100%;
  height: 5px;
  display: block;
  margin-top: 3px;
  border-radius: 0;
}
.status-label {
  display: block;
  align-items: center;
  color: colors.$font-default;
}
.status-display {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
}
.status-with-indicator {
  display: inline-flex;
  width: max-content;
  flex-direction: column;
  align-items: stretch;
}
.status-reason {
  display: inline-flex;
  align-items: center;
  margin-left: 4px;
  padding: 0;
  border: 0;
  background: transparent;
  color: colors.$font-default;
  font: inherit;
  line-height: 1;
  cursor: help;

  &:focus-visible {
    outline: 2px solid colors.$link;
    outline-offset: 2px;
  }
}
.group-attendance {
  margin-bottom: 20px;
}
</style>
