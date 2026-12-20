<template>
  <card-wrapper :header-config="headerConfig" max-height>
    <template #header-action>
      <a
        v-if="officialNotice"
        :href="officialNotice.url"
        class="official-notice"
        target="_blank"
        rel="noopener noreferrer"
      >
        {{ $t('card.official-notice') }}
      </a>
    </template>
    <div class="agenda-items">
      <div class="agenda-item-headers">
        <div>{{ $t('agenda-items') }}</div>
        <div>{{ $t('material') }}</div>
      </div>
      <div
        v-for="agendaItem in agendaItems"
        :id="agendaItem.id"
        :key="agendaItem.id"
        class="agenda-item"
      >
        <div class="name">{{ agendaItemTitle(agendaItem) }}</div>
        <div class="material">
          <div v-for="link in agendaItem.documents" :key="link.id" class="link">
            <a :href="link.url" class="funblue-light-hover" target="_blank">
              {{ link.name }}
            </a>
          </div>
        </div>
      </div>
    </div>
    <div v-if="documents.length" class="agenda-links">
      <div v-for="link in documents" :key="link.id" class="link">
        <a
          :href="link.url"
          class="nav-icon nav-icon-transcripts"
          target="_blank"
        >
          {{ link.name }}
        </a>
      </div>
    </div>
  </card-wrapper>
</template>

<script>
import common from '@/_mixins/common.js';
import { sessionHeader } from '@/_mixins/altHeaders.js';
import { sessionAgendaContextUrl } from '@/_mixins/contextUrls.js';

export default {
  name: 'CardSessionAgendaItems',
  mixins: [common, sessionAgendaContextUrl, sessionHeader],
  cardInfo: {
    doubleWidth: true,
  },
  data() {
    const { cardData } = this.$root.$options.contextData;

    const sessionDocuments = cardData?.data?.results?.documents || [];
    const isKomen = this.$i18n.locale === 'sl-obcina-komen';
    const agendaItems = cardData?.data?.results?.agenda_items || [];
    const officialNotice = isKomen
      ? sessionDocuments.find((link) =>
          link.url?.startsWith(
            'https://www.komen.si/novice/seje-obcinskega-sveta/',
          ),
        )
      : null;

    return {
      session: cardData?.data?.session || {},
      agendaItems,
      officialNotice,
      documents: isKomen ? [] : sessionDocuments,
    };
  },
  methods: {
    agendaItemTitle({ name, order }) {
      if (this.$i18n.locale !== 'sl-obcina-komen' || !(order > 0)) {
        return name;
      }
      return /^\d+\.\s/.test(name?.trimStart()) ? name : `${order}. ${name}`;
    },
  },
};
</script>

<style lang="scss" scoped>
@use 'parlassets/scss/breakpoints';
@use 'parlassets/scss/colors';

.agenda-items {
  .agenda-item-headers,
  .agenda-item {
    display: flex;

    > div {
      flex: 1;
      padding: 0 15px;
    }
  }

  .agenda-item-headers {
    color: colors.$font-default;
    font-size: 14px;
    font-weight: 500;
    text-transform: uppercase;
    white-space: nowrap;
  }

  .agenda-item {
    background: colors.$background;
    margin: 12px 0;

    &:target {
      background: colors.$link-hover-background;
    }

    > div {
      padding: 15px;

      &:nth-child(2) {
        border-left: 2px solid colors.$font-placeholder;
      }
    }

    .name {
      font-size: 14px;
      line-height: 20px;
      font-weight: 300;
      font-family: 'Roboto Slab', serif;
    }

    .material {
      .link {
        display: block;

        &:not(:last-child) {
          margin-bottom: 14px;
        }
      }
    }
  }
}

.official-notice {
  margin-inline: auto 20px;
  padding: 8px 12px;
  background-color: colors.$tab-passive;
  color: colors.$white;
  text-align: center;

  &:hover,
  &:focus-visible {
    background-color: colors.$tab-hover;
    color: colors.$white;
    text-decoration: none;
  }
}

.agenda-links {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin: 16px 0;

  .link {
    display: block;

    a {
      display: block;
      font-size: 16px;
      font-weight: 300;
      line-height: 30px;
      padding: 10px 30px;
      color: colors.$white;
      border: none;
      background-color: colors.$tab-passive;

      &:hover {
        color: colors.$white;
        background-color: colors.$tab-hover;
        text-decoration: none;
      }

      @include breakpoints.respond-to(mobile) {
        font-size: 14px;
        padding: 6px 16px;
      }
    }

    .nav-icon {
      background-size: 24px 100%;
      background-repeat: no-repeat;
      background-position: 24px center;
      padding-left: 60px;

      @include breakpoints.respond-to(mobile) {
        padding-left: 40px;
        background-size: 18px 100%;
        background-position: 14px center !important;
      }
    }

    .nav-icon-transcripts {
      background-image: url('#{get-parlassets-url()}/icons/navigation/transcripts.svg');
      background-size: 29px 100%;
      background-position: 21px center;

      @include breakpoints.respond-to(mobile) {
        background-size: 22px 100%;
      }
    }
  }
}
</style>
