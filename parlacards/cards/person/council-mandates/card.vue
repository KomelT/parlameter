<template>
  <card-wrapper :header-config="headerConfig" half-height>
    <scroll-shadow ref="shadow">
      <div
        class="council-mandates date-list"
        @scroll="$refs.shadow.check($event.currentTarget)"
      >
        <empty-state v-if="!results.length" small />
        <template v-else>
          <a
            v-for="mandate in results"
            :key="mandate.id"
            :href="getMandateLink(mandate)"
            class="council-mandate funblue-light-hover"
          >
            <strong>{{ mandate.name }}</strong>
            <span v-if="mandate.groups?.length">
              {{ mandate.groups.join(', ') }}
            </span>
          </a>
        </template>
      </div>
    </scroll-shadow>
  </card-wrapper>
</template>

<script>
import common from '@/_mixins/common.js';
import { personOverviewContextUrl } from '@/_mixins/contextUrls.js';
import { personHeader } from '@/_mixins/altHeaders.js';
import { personOgImage } from '@/_mixins/ogImages.js';
import { personTitle } from '@/_mixins/titles.js';
import EmptyState from '@/_components/EmptyState.vue';
import ScrollShadow from '@/_components/ScrollShadow.vue';

export default {
  name: 'CardPersonCouncilMandates',
  components: { EmptyState, ScrollShadow },
  mixins: [
    common,
    personHeader,
    personOgImage,
    personOverviewContextUrl,
    personTitle,
  ],
  data() {
    return {
      results: this.$root.$options.contextData.cardData?.data?.results || [],
    };
  },
  methods: {
    getMandateLink(mandate) {
      const { urls, siteMap } = this.$root.$options.contextData;
      const url = new URL(`${urls.site}/${siteMap.landing.members}`);
      url.searchParams.set('mandat', mandate.id);
      return url.toString();
    },
  },
};
</script>

<style lang="scss" scoped>
@use 'parlassets/scss/colors';

.council-mandates {
  height: 180px;
  overflow-y: auto;
}

.council-mandate {
  border-bottom: 1px solid colors.$font-placeholder;
  color: colors.$font-default;
  display: block;
  padding: 12px 10px;
  text-decoration: none;

  &:last-child {
    border-bottom: 0;
  }

  strong,
  span {
    display: block;
  }

  strong {
    font-family: 'Roboto Slab', 'Times New Roman', serif;
    font-size: 15px;
    font-weight: 300;
  }

  span {
    font-size: 13px;
    margin-top: 4px;
  }
}
</style>
