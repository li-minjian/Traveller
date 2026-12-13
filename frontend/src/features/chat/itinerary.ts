/**
 * Itinerary data model: the structured list of steps the planning agent
 * builds while chatting. Each step is a place with metadata, grouped by day.
 */

/** The external reference card shown below a stop's estimated time. */
export type ItineraryReference = {
  /** Short source/provider name shown in the card eyebrow. */
  label: string;
  /** Category and place, e.g. "Stay · Copenhagen". */
  meta: string;
  /** Visible link text, e.g. "Booking.com ↗". */
  linkLabel: string;
  /** External website; the card is only rendered when this is set. */
  url: string;
};

/** A single itinerary step (place to visit). */
export type ItineraryStep = {
  id: string;
  /** 1-based index across all days. */
  index: number;
  name: string;
  /** Short subtitle (neighbourhood, type of attraction). */
  subtitle: string | null;
  /**
   * Estimated visit duration in minutes. The backend does not provide this
   * yet; the list falls back to a placeholder until it does.
   */
  estimatedMinutes: number | null;
  /** Transport mode shown before the estimated time, e.g. "Flight". */
  transport: string | null;
  /** Descriptive tags like "First-timers welcome", "Highly rated". */
  tags: string[];
  /** URL of a representative image. */
  imageUrl: string | null;
  /** External reference card; only rendered when a URL is present. */
  reference: ItineraryReference | null;
  /** Latitude for the map marker. */
  lat: number | null;
  /** Longitude for the map marker. */
  lng: number | null;
};

/** One day of the itinerary. */
export type ItineraryDay = {
  dayNumber: number;
  /** Short theme for the day, e.g. "Historic core + tapas crawl". */
  theme: string | null;
  /** Neighbourhoods or area covered. */
  area: string | null;
  /** A short agent-written brief shown in the chat for this day. */
  summary: string | null;
  /** Two or three words shown below the day in the bottom timeline. */
  tagline: string;
  /** Estimated spend for the day in EUR. Demo data until pricing is served. */
  estimatedCost: number;
  steps: ItineraryStep[];
};

/**
 * Demo cost split shown in the "Kosten" panel. These values are illustrative:
 * the backend does not expose itinerary pricing yet, so the UI keeps the
 * breakdown next to the itinerary that produced it.
 */
export type ItineraryCosts = {
  /** Default trip budget in EUR, used until the planner has one. */
  budget: number;
  flights: number;
  transport: number;
  stay: number;
};

/** Full itinerary built by the planning agent. */
export type Itinerary = {
  /** Search query or trip title. */
  title: string;
  /** Headline destination used before the planner knows one. */
  destination: string;
  /** Short travel-style label shown as the selected preference chip. */
  vibe: string;
  costs: ItineraryCosts;
  days: ItineraryDay[];
};

/** An empty itinerary with no steps. */
export const emptyItinerary: Itinerary = {
  title: '',
  destination: '',
  vibe: '',
  costs: { budget: 0, flights: 0, transport: 0, stay: 0 },
  days: [],
};

/** Sum of the cost breakdown, i.e. the amount shown on the total button. */
export function totalCost(costs: ItineraryCosts): number {
  return costs.flights + costs.transport + costs.stay;
}

/**
 * Wikimedia Commons serves the place photos without an API key. The special
 * redirect resolves a file name to the scaled thumbnail.
 */
function commonsImage(file: string, width = 640): string {
  return `https://commons.wikimedia.org/wiki/Special:Redirect/file/${encodeURIComponent(
    file,
  )}?width=${width}`;
}

/**
 * Demo itinerary for Barcelona. In production the agent would populate this
 * from the chat; for now we use it as static data so the three-panel layout
 * is usable immediately.
 */
export const demoItinerary: Itinerary = {
  title: 'weekend trip nach barcelona',
  destination: 'Barcelona',
  vibe: 'City & culture',
  costs: {
    budget: 900,
    flights: 238,
    transport: 17.5,
    stay: 364,
  },
  days: [
    {
      dayNumber: 1,
      theme: 'Historic core + tapas crawl',
      area: 'Gothic Quarter, El Born, La Rambla',
      summary:
        'Start in the Gothic Quarter and let the alleys pull you toward the cathedral, then graze your way through La Boqueria and finish with tapas around Plaça Reial.',
      tagline: 'Historic',
      estimatedCost: 176.65,
      steps: [
        {
          id: 'step-1',
          index: 1,
          name: 'Barrio Gótico (Barri Gòtic)',
          subtitle: null,
          estimatedMinutes: null,
          transport: null,
          tags: ['First-timers welcome', 'Highly rated'],
          imageUrl: commonsImage('Barri Gotic, Barcelona (P1170658).jpg'),
          reference: {
            label: 'TURISME BCN',
            meta: 'Gòtic · BCN',
            linkLabel: 'Website ↗',
            url: 'https://www.barcelonaturisme.com/wv3/en/page/1201/barri-gotic.html',
          },
          lat: 41.3826,
          lng: 2.1745,
        },
        {
          id: 'step-2',
          index: 2,
          name: 'Mercat de la Boqueria',
          subtitle: 'Shopping · Farmers Markets',
          estimatedMinutes: null,
          transport: null,
          tags: ['First-timers welcome', 'Highly rated'],
          imageUrl: commonsImage('La Boqueria.JPG'),
          reference: {
            label: 'LA BOQUERIA',
            meta: 'Market · BCN',
            linkLabel: 'Website ↗',
            url: 'https://www.boqueria.barcelona/',
          },
          lat: 41.3816,
          lng: 2.1719,
        },
        {
          id: 'step-3',
          index: 3,
          name: 'Catedral de Barcelona',
          subtitle: null,
          estimatedMinutes: null,
          transport: null,
          tags: [],
          imageUrl: commonsImage('Catedral de Barcelona - 50270508626.jpg'),
          reference: {
            label: 'CATEDRAL BCN',
            meta: 'Cathedral · BCN',
            linkLabel: 'Website ↗',
            url: 'https://catedralbcn.org/',
          },
          lat: 41.3839,
          lng: 2.1763,
        },
        {
          id: 'step-4',
          index: 4,
          name: 'Plaça Reial',
          subtitle: 'Historical landmark',
          estimatedMinutes: null,
          transport: null,
          tags: ['Highly rated'],
          imageUrl: commonsImage('Plaça Reial, Barcelona.jpg'),
          reference: {
            label: 'TURISME BCN',
            meta: 'Plaça Reial · BCN',
            linkLabel: 'Website ↗',
            url: 'https://www.barcelonaturisme.com/wv3/en/page/1203/placa-reial.html',
          },
          lat: 41.3799,
          lng: 2.1751,
        },
      ],
    },
    {
      dayNumber: 2,
      theme: 'Gaudí masterpieces',
      area: 'Eixample, Park Güell',
      summary:
        'Give Gaudí a full day: the Sagrada Família in the morning, Casa Batlló on Passeig de Gràcia, and Park Güell for the late-afternoon light.',
      tagline: 'Gaudí',
      estimatedCost: 318.2,
      steps: [
        {
          id: 'step-5',
          index: 5,
          name: 'Basílica de la Sagrada Família',
          subtitle: 'Architectural landmark',
          estimatedMinutes: null,
          transport: null,
          tags: ['First-timers welcome', 'Highly rated'],
          imageUrl: commonsImage('Sagrada Familia 03.jpg'),
          reference: {
            label: 'SAGRADA FAMÍLIA',
            meta: 'Basilica · BCN',
            linkLabel: 'Website ↗',
            url: 'https://sagradafamilia.org/',
          },
          lat: 41.4036,
          lng: 2.1744,
        },
        {
          id: 'step-6',
          index: 6,
          name: 'Casa Batlló',
          subtitle: 'Architecture · Museum',
          estimatedMinutes: null,
          transport: null,
          tags: ['Highly rated'],
          imageUrl: commonsImage(
            'Casa Batllo Overview Barcelona Spain cut.jpg',
          ),
          reference: {
            label: 'CASA BATLLÓ',
            meta: 'Museum · BCN',
            linkLabel: 'Website ↗',
            url: 'https://www.casabatllo.es/',
          },
          lat: 41.3916,
          lng: 2.1649,
        },
        {
          id: 'step-7',
          index: 7,
          name: 'Park Güell',
          subtitle: 'Park · Gaudí',
          estimatedMinutes: null,
          transport: null,
          tags: ['First-timers welcome'],
          imageUrl: commonsImage('Park Güell 01.jpg'),
          reference: {
            label: 'PARK GÜELL',
            meta: 'Park · BCN',
            linkLabel: 'Website ↗',
            url: 'https://parkguell.barcelona/',
          },
          lat: 41.4145,
          lng: 2.1527,
        },
      ],
    },
    {
      dayNumber: 3,
      theme: 'Big views day',
      area: 'Montjuïc, Barceloneta',
      summary:
        'Make Day 3 your "big views" day: go up Montjuïc, take your time with one major museum if you\'re in the mood, then aim for sunset viewpoints. This day feels different from the city-core days, which is exactly what you want on a weekend.',
      tagline: 'Views',
      estimatedCost: 124.65,
      steps: [
        {
          id: 'step-8',
          index: 8,
          name: 'Montjuïc Castle',
          subtitle: 'Fortress · Viewpoint',
          estimatedMinutes: null,
          transport: null,
          tags: [],
          imageUrl: commonsImage(
            'Barcelona - Montjuïc - Castell de Montjuïc 1799 - Carretera de Montjuïc - Panorama View of the Castle 03.jpg',
          ),
          reference: {
            label: 'TURISME BCN',
            meta: 'Montjuïc · BCN',
            linkLabel: 'Website ↗',
            url: 'https://www.barcelonaturisme.com/wv3/en/page/1213/montjuic-castle.html',
          },
          lat: 41.3633,
          lng: 2.1661,
        },
        {
          id: 'step-9',
          index: 9,
          name: 'Barceloneta Beach',
          subtitle: 'Beach · Waterfront',
          estimatedMinutes: null,
          transport: null,
          tags: ['Beaches and waterfront'],
          imageUrl: commonsImage('Platja de la Barceloneta 02.jpg'),
          reference: {
            label: 'TURISME BCN',
            meta: 'Barceloneta · BCN',
            linkLabel: 'Website ↗',
            url: 'https://www.barcelonaturisme.com/wv3/en/page/1210/barceloneta-beach.html',
          },
          lat: 41.3785,
          lng: 2.192,
        },
        {
          id: 'step-10',
          index: 10,
          name: "Museu Nacional d'Art de Catalunya",
          subtitle: 'Art museum',
          estimatedMinutes: null,
          transport: null,
          tags: ['Museums and culture', 'Highly rated'],
          imageUrl: commonsImage(
            '(Barcelona) Palau Nacional - National Museum of Art of Catalunya.jpg',
          ),
          reference: {
            label: 'MNAC',
            meta: 'Museum · BCN',
            linkLabel: 'Website ↗',
            url: 'https://www.museunacional.cat/en',
          },
          lat: 41.3685,
          lng: 2.1535,
        },
        {
          id: 'step-11',
          index: 11,
          name: 'Lluis Companys Olympic Stadium',
          subtitle: 'Sports venue',
          estimatedMinutes: null,
          transport: null,
          tags: [],
          imageUrl: commonsImage(
            'Estadi Olímpic Lluís Companys Mai 2013.jpg',
          ),
          // No dedicated official site; the reference card stays hidden.
          reference: null,
          lat: 41.3647,
          lng: 2.1555,
        },
        {
          id: 'step-12',
          index: 12,
          name: 'Port Olímpic',
          subtitle: 'Marina · Dining',
          estimatedMinutes: null,
          transport: null,
          tags: ['Beaches and waterfront'],
          imageUrl: commonsImage(
            '22 01 21 Port Olímpic 0501 RalfR wp.jpg',
          ),
          reference: {
            label: 'PORT OLÍMPIC',
            meta: 'Marina · BCN',
            linkLabel: 'Website ↗',
            url: 'https://www.portolimpic.barcelona/',
          },
          lat: 41.3882,
          lng: 2.199,
        },
      ],
    },
  ],
};

/** All steps across all days, in order. */
export function allSteps(itinerary: Itinerary): ItineraryStep[] {
  return itinerary.days.flatMap((day) => day.steps);
}

/** All steps that have coordinates. */
export function mappableSteps(
  itinerary: Itinerary,
): (ItineraryStep & { lat: number; lng: number })[] {
  return allSteps(itinerary).filter(
    (step): step is ItineraryStep & { lat: number; lng: number } =>
      step.lat !== null && step.lng !== null,
  );
}
