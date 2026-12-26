// The demo's example answers. Live retrieval replaces this file; lookup.js and lookup.html stay as they are.
// Whatever replaces it must provide window.LookupSource with the same four parts. NOTES.md describes each field.
//
// Facts and passages were checked against the linked pages on 7 December 2026. "…" marks words left out.
// The handbook's online copy has lost some spaces in its list of countries. They are put back here.
(() => {
  const SOURCES = {
    handbook: {
      title: "Vervet Monkey, Chlorocebus pygerythrus",
      publisher: "Handbook of the Mammals of the World, volume 3 (Lynx Edicions, 2013)",
      url: "https://zenodo.org/records/6863259",
    },
    wisconsin: {
      title: "Vervet monkey factsheet",
      publisher: "Wisconsin National Primate Research Center",
      url: "https://primate.wisc.edu/primate-info-net/pin-factsheets/pin-factsheet-vervet-monkey/",
    },
    dryas: {
      title: "The Genome of the Endangered Dryas Monkey Provides New Insights into the Evolutionary History of the Vervets",
      publisher: "Molecular Biology and Evolution, 2020",
      url: "https://pmc.ncbi.nlm.nih.gov/articles/PMC6984364/",
    },
    genomes: {
      title: "Ancient hybridization and strong adaptation to viruses across African vervet monkey populations",
      publisher: "Nature Genetics, 2017",
      url: "https://pmc.ncbi.nlm.nih.gov/articles/PMC5709169/",
    },
    colour: {
      title: "Sexual Signaling and Sociosexual Behaviors in Relation to Rank, Parasites, Hormones, and Age in Male Vervet Monkeys in Uganda",
      publisher: "American Journal of Primatology, 2025",
      url: "https://pmc.ncbi.nlm.nih.gov/articles/PMC11666871/",
    },
  };

  const SPLIT = {
    source: "dryas",
    passage: ["the Dryas monkey represents a sister lineage to the vervets … and has diverged from them ∼1.4 Ma"],
    note: "“Ma” means million years ago. This is an estimate from DNA, for all the vervet species together.",
  };
  const FACE = {
    source: "handbook",
    passage: ["Cheek whiskers are very short and combine with a white brow band to completely encircle the otherwise black face"],
  };
  const PLACES = {
    source: "handbook",
    passage: ["Savanna, open woodland, forest-grassland mosaic, forest edge, cultivated areas, and highland regions to 1800 m above sea level."],
  };

  const VERVET = {
    id: "vervet",
    facts: [
      { value: "1.4 million years", label: "since they and the Dryas monkey parted", evidence: SPLIT },
      { value: "1,800 m", label: "how high above the sea they live", evidence: PLACES },
    ],
    question: "What is a vervet monkey, why do they look like that, and where did they come from?",
    image: {
      src: "media/vervet-graskop.jpg",
      alt: "A vervet monkey sitting on a rock with one hand raised. It has grey fur, a black face and a white band across its brow.",
      caption: "Vervet monkey near Graskop, South Africa",
      credit: "Charles J. Sharp",
      url: "https://commons.wikimedia.org/wiki/File:Vervet_monkey_(Chlorocebus_pygerythrus)_Graskop_2.jpg",
      licence: "CC BY-SA 4.0",
      licenceUrl: "https://creativecommons.org/licenses/by-sa/4.0/",
    },
    sources: SOURCES,
    chapters: [
      {
        id: "overview",
        title: "Overview",
        sentences: [
          { text: "A vervet is a grey or olive monkey with a black face, framed by a white brow band and short cheek whiskers.",
            evidence: { source: "handbook", passage: ["grizzled-gray or olive above.", ...FACE.passage] } },
          { text: "It lives in savanna and open woodland in eastern and southern Africa.",
            evidence: { source: "handbook", passage: ["Savanna, open woodland, forest-grassland mosaic, forest edge, cultivated areas …", "Botswana, Zimbabwe, S Mozambique, Namibia, South Africa … S Ethiopia … SW Somalia, E Uganda, Kenya, and N Tanzania."] } },
          { text: "The vervets split from their sister line, the Dryas monkey, about 1.4 million years ago.", evidence: SPLIT },
        ],
        open: "Why they look the way they do is only partly understood. The Evolution chapter has what is known.",
      },
      {
        id: "appearance",
        title: "Appearance",
        sentences: [
          { text: "The back is a grizzled grey or olive. The hands, feet and tip of the tail are darker, and often black.",
            evidence: { source: "handbook", passage: ["grizzled-gray or olive above. This color extends to outer surfaces of limbs … and is darker (often black) on hands, feet, and tail tip."] } },
          { text: "A white brow band and short cheek whiskers circle the black face.", evidence: FACE },
          { text: "Males have a turquoise-blue scrotum, and the shade can vary.",
            evidence: { source: "handbook", passage: ["Scrotum is turquoise-blue; this color has been found to vary in some study subjects, perhaps related to stress, nutrition, or dominance status."] } },
          { text: "Babies are born with dark hair and a pale face, which darkens over their first few months.",
            evidence: { source: "handbook", passage: ["The neonatal hair is dark …", "The face is pale at birth, turning darker gradually over the first few months."] } },
        ],
      },
      {
        id: "habitat",
        title: "Habitat",
        sentences: [
          { text: "Vervets live in savanna, open woodland, forest edges and farmland.", evidence: PLACES },
          { text: "They are generally missing from deserts and deep forest.",
            evidence: { source: "handbook", passage: ["They are generally absent from desert areas and deep forest."] } },
          { text: "What seems to limit them is water, and trees to sleep in.",
            evidence: { source: "wisconsin", passage: ["their only limitation seems to be water availability and the presence of sleeping trees"], note: "This page describes all the vervet species together." } },
          { text: "They are active by day and spend most of their time on the ground.",
            evidence: { source: "handbook", passage: ["Vervet Monkeys are diurnal and mainly terrestrial."] } },
        ],
      },
      {
        id: "evolution",
        title: "Evolution",
        sentences: [
          { text: "The vervets split from their sister line, the Dryas monkey, about 1.4 million years ago.", evidence: SPLIT },
          { text: "Vervet groups then drifted apart gradually and kept interbreeding, rather than splitting cleanly.",
            evidence: { source: "genomes", passage: ["gradual divergence and gene flow rather than following a simple branching pattern"], note: "From the DNA of 163 vervets across Africa and the Caribbean. “Gene flow” means they were still interbreeding." } },
          { text: "In a Ugandan study, higher-ranking males had a brighter scrotum, so its colour may signal rank or age.",
            evidence: { source: "colour", passage: ["genital color may serve as an intra‐ and/or intersexual signal of male dominance rank and age"], note: "The same paper says earlier research found no link between rank and scrotal colour." } },
        ],
        open: "A use today doesn't prove how a colour began. These sources don't show why the blue skin or black face first evolved, or exactly where in Africa the first vervets lived.",
      },
    ],
    media: [
      { type: "video", title: "Male vervet on a log", publisher: "Bernard Dupont, Kruger National Park", duration: "0:13",
        thumbnail: "media/vervet-kruger-poster.jpg", file: "media/vervet-kruger.mp4",
        url: "https://commons.wikimedia.org/wiki/File:Vervet_Monkey_(Chlorocebus_pygerythrus)_male_....webm", licence: "CC BY-SA 2.0", licenceUrl: "https://creativecommons.org/licenses/by-sa/2.0/" },
      { type: "short", title: "Monkeys spot a snake", publisher: "Vervet Monkey Foundation", site: "YouTube", duration: "0:54",
        youtube: "zFBffBohVpo", url: "https://www.youtube.com/shorts/zFBffBohVpo" },
      { type: "image", title: "Three vervets at Lake Nakuru, Kenya", publisher: "Diego Delso",
        thumbnail: "media/vervets-nakuru.jpg", position: "50% 8%", file: "media/vervets-nakuru.jpg", alt: "Three vervet monkeys sitting among fallen branches",
        url: "https://commons.wikimedia.org/wiki/File:Cercopitecos_verdes_(Chlorocebus_pygerythrus),_parque_nacional_del_lago_Nakuru,_Kenia,_2024-05-18,_DD_78.jpg", licence: "CC BY-SA 4.0", licenceUrl: "https://creativecommons.org/licenses/by-sa/4.0/" },
      { type: "article", title: "Sex differences in the acoustic structure of terrestrial alarm calls in vervet monkeys", publisher: "American Journal of Primatology, 2025", site: "PubMed Central",
        url: "https://pmc.ncbi.nlm.nih.gov/articles/PMC11650924/" },
    ],
  };

  // One chapter and no media, so this answer also shows what is left out when there is nothing to put there.
  const TODAY = {
    id: "vervet-range",
    question: "Where do they live today?",
    image: {
      src: "media/vervet-tarangire.jpg",
      position: "50% 12%",
      alt: "A vervet monkey sitting on a branch in a tree, its long tail hanging down",
      caption: "Vervet monkey in Tarangire National Park, Tanzania",
      credit: "Diego Delso",
      url: "https://commons.wikimedia.org/wiki/File:Cercopiteco_verde_(Chlorocebus_pygerythrus),_parque_nacional_de_Tarangire,_Tanzania,_2024-05-24,_DD_02.jpg",
      licence: "CC BY-SA 4.0",
      licenceUrl: "https://creativecommons.org/licenses/by-sa/4.0/",
    },
    sources: { handbook: SOURCES.handbook, wisconsin: SOURCES.wisconsin },
    chapters: [{
      id: "range",
      title: "Where they live",
      sentences: [
        { text: "Vervet monkeys live in eastern and southern Africa, from southern Ethiopia and Somalia to South Africa.",
          evidence: { source: "handbook", passage: ["S Ethiopia … SW Somalia, E Uganda, Kenya, and N Tanzania.", "Botswana, Zimbabwe, S Mozambique, Namibia, South Africa …"], note: "The handbook lists each subspecies separately. These are two of its five." } },
        { text: "They also live on islands off Tanzania, including Pemba and Mafia.",
          evidence: { source: "handbook", passage: ["E Tanzania (Pemba and Mafia Is)."] } },
        { text: "The monkeys on St Kitts, Nevis and Barbados are a related species, the green monkey, taken there in the late 1600s.",
          evidence: { source: "wisconsin", passage: ["introduced in the late 1600s to the islands of St. Kitts, Nevis, and Barbados"], note: "The sentence is about Chlorocebus sabaeus, the green monkey." } },
      ],
      open: "This range was published in 2013. Any change since then isn't covered here.",
    }],
    media: [],
  };

  const plain = text => text.toLowerCase().replace(/[^a-z0-9 ]/g, "").replace(/\s+/g, " ").trim();

  window.LookupSource = {
    /** Shown at the top of the page. Set to "" once answers are live. */
    label: "Demo with saved answers",
    /** The question the page opens with. */
    opening: VERVET.question,
    /** Follow-ups to offer under an answer. */
    suggestions: result => result.id === VERVET.id ? [TODAY.question] : [],
    /** Resolves to { result } for an answer, or { message } when there isn't one. Reject if the lookup failed. */
    async ask(question, previous) {
      const result = [VERVET, TODAY].find(answer => plain(answer.question) === plain(question));
      return result ? { result } : { message: `This demo can only answer “${TODAY.question}” Your question wasn't sent anywhere.` };
    },
  };
})();
