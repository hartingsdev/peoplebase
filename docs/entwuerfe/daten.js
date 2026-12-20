// Erfundene Personen für die Entwürfe
const P = [
 {id:"anna",v:"Anna",n:"Muster",b:"Tischlermeisterin",f:"Beispiel GmbH",w:"Chor in Aachen, seit 2014",k:"Familie",tel:[["Mobil","+49 241 5550101"],["Ferienhaus","+49 2408 5550103"]],mail:"anna@example.org",ort:"Aachen",adr:"Musterweg 12, 52062 Aachen",g:"29. Dezember 1985",in:9,wird:41,notiz:"Mag Tee, keinen Kaffee. Hat den Esstisch gebaut, der Nussbaum kam von ihren Großeltern.",h:14},
 {id:"david",v:"David",n:"Okonkwo",b:"Arzt",f:"",w:"Über Anna, Sommerfest 2016",k:"Familie",tel:[["Mobil","+49 241 5550111"]],mail:"david@example.org",ort:"Aachen",adr:"Musterweg 12, 52062 Aachen",g:"3. März 1983",notiz:"Läuft Marathon. Vegetarier.",h:200},
 {id:"ben",v:"Ben",n:"Muster",b:"Schüler",f:"",w:"Annas Sohn",k:"Familie",tel:[],mail:"",ort:"Aachen",adr:"",g:"5. Januar 2016",in:16,wird:11,notiz:"Wünscht sich ein Teleskop.",h:35},
 {id:"clara",v:"Clara",n:"Muster",b:"",f:"",w:"Annas Tochter",k:"Familie",tel:[],mail:"",ort:"Aachen",adr:"",g:"17. August 2019",notiz:"",h:330},
 {id:"gisela",v:"Gisela",n:"Muster-Brandt",b:"Im Ruhestand",f:"",w:"Annas Mutter",k:"Familie",tel:[["Festnetz","+49 2403 5550122"]],mail:"",ort:"Eschweiler",adr:"Am Markt 3, 52249 Eschweiler",g:"11. Januar 1957",in:22,wird:70,notiz:"Am besten abends anrufen.",h:280},
 {id:"jonas",v:"Jonas",n:"Brandt",b:"Fotograf",f:"Selbstständig",w:"Annas Bruder, Umzug 2019",k:"Familie",tel:[["Mobil","+49 151 5550133"]],mail:"jonas@example.org",ort:"Köln",adr:"Beispielstraße 8, 50667 Köln",g:"22. Mai 1988",notiz:"",h:260},
 {id:"cem",v:"Cem",n:"Yıldız",b:"Ingenieur",f:"Nordlicht AG",w:"Klettern, seit 2018",k:"Freunde",tel:[["Mobil","+49 160 5550144"]],mail:"cem@example.org",ort:"Aachen",adr:"Testallee 21, 52066 Aachen",g:"2. Februar 1987",notiz:"Schuldet mir noch ein Seil.",h:170},
 {id:"greta",v:"Greta",n:"Voss",b:"Lehrerin",f:"",w:"Chor in Aachen",k:"Freunde",tel:[["Mobil","+49 170 5550155"]],mail:"greta@example.org",ort:"Aachen",adr:"",g:"9. Juni 1984",notiz:"",h:310},
 {id:"fatima",v:"Fatima",n:"Haddad",b:"Architektin",f:"Studio Beispiel",w:"Studium, gleiche WG",k:"Freunde",tel:[["Mobil","+49 172 5550166"]],mail:"fatima@example.org",ort:"Berlin",adr:"",g:"30. Dezember 1986",in:10,wird:40,notiz:"Zum Vierzigsten: Buch über Brutalismus.",h:350},
 {id:"oskar",v:"Oskar",n:"Reuter",b:"",f:"",w:"Brettspielabend",k:"Freunde",tel:[["Mobil","+49 175 5550177"]],mail:"",ort:"Aachen",adr:"",g:"14. September 1990",notiz:"",h:110},
 {id:"marek",v:"Marek",n:"Novák",b:"Teamleiter",f:"Nordlicht AG",w:"Arbeit, seit 2021",k:"Arbeit",tel:[["Arbeit","+49 221 5550188"]],mail:"marek@example.org",ort:"Köln",adr:"",g:"",notiz:"",h:220},
 {id:"oezlem",v:"Özlem",n:"Aydın",b:"Entwicklerin",f:"Nordlicht AG",w:"Arbeit, Team Plattform",k:"Arbeit",tel:[["Arbeit","+49 221 5550199"]],mail:"oezlem@example.org",ort:"Köln",adr:"",g:"6. November 1992",notiz:"",h:20},
 {id:"lena",v:"Lena",n:"Fischer",b:"",f:"",w:"",k:"",neu:"Gestern, Handy",tel:[["Mobil","+49 176 5550200"]],mail:"",ort:"",adr:"",g:"",notiz:"",h:60},
 {id:"tom",v:"Tom",n:"Engel",b:"",f:"",w:"",k:"",neu:"Vor 4 Tagen, eM Client",tel:[["Mobil","+49 177 5550211"]],mail:"tom@example.org",ort:"",adr:"",g:"",notiz:"",h:190},
];
const R = [["anna","david","Ehemann","Ehefrau"],["anna","ben","Sohn","Mutter"],["anna","clara","Tochter","Mutter"],["david","ben","Sohn","Vater"],["david","clara","Tochter","Vater"],["ben","clara","Schwester","Bruder"],["anna","gisela","Mutter","Tochter"],["jonas","gisela","Mutter","Sohn"],["anna","jonas","Bruder","Schwester"],["ben","gisela","Großmutter","Enkel"],["clara","gisela","Großmutter","Enkelin"],["anna","cem","Bester Freund","Beste Freundin"],["anna","greta","Freundin","Freundin"],["cem","oskar","Freund","Freund"],["cem","fatima","Freundin","Freund"],["cem","marek","Chef","Mitarbeiter"],["cem","oezlem","Kollegin","Kollege"],["marek","oezlem","Mitarbeiterin","Chef"]];
const von = id => P.find(p=>p.id===id);
const rel = id => R.flatMap(([a,b,x,y])=>a===id?[{p:von(b),als:x}]:b===id?[{p:von(a),als:y}]:[]);
const name = p => `${p.v} ${p.n}`;
const ini = p => p.v[0]+p.n[0];
const av = (p,g="") => `<span class="av ${g}" style="--h:${p.h}" aria-hidden="true">${ini(p)}</span>`;
const I = {
 suche:'<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',menschen:'<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.8a3.5 3.5 0 0 1 0 6.4M18.5 14.4a6.5 6.5 0 0 1 3 5.6"/>',
 netz:'<circle cx="5" cy="6" r="2.5"/><circle cx="19" cy="8" r="2.5"/><circle cx="11" cy="18" r="2.5"/><path d="m7.4 6.5 9.2 1.1M6.3 8.2l3.6 7.6M17.4 10l-4.8 6"/>',
 kuchen:'<path d="M4 21h16M5 21v-8a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v8M5 16c1.2 1.2 2.4 1.2 3.5 0 1.2 1.2 2.3 1.2 3.5 0 1.2 1.2 2.3 1.2 3.5 0 1.1 1.2 2.3 1.2 3.5 0M12 11V7M12 4.2v.1"/>',
 verlauf:'<path d="M3.5 12a8.5 8.5 0 1 0 2.6-6.1L3.5 8.3M3.5 4v4.3h4.3M12 7.5V12l3 2"/>',schluessel:'<circle cx="8" cy="15" r="4.5"/><path d="m11.3 11.7 8.2-8.2M16 7l3 3"/>',
 telefon:'<path d="M5 3.5h3.2l1.6 4.2-2 1.6a12 12 0 0 0 5.9 5.9l1.6-2 4.2 1.6V18a2.5 2.5 0 0 1-2.7 2.5A16.5 16.5 0 0 1 2.5 6.2 2.5 2.5 0 0 1 5 3.5Z"/>',mail:'<rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="m4 7.5 8 6 8-6"/>',
 ort:'<path d="M12 21s7-6.1 7-11a7 7 0 1 0-14 0c0 4.9 7 11 7 11Z"/><circle cx="12" cy="10" r="2.5"/>',stift:'<path d="M4 20h4L19 9l-4-4L4 16v4ZM13 7l4 4"/>',plus:'<path d="M12 5v14M5 12h14"/>',
 eingang:'<path d="M3.5 13h4.6l1.4 2.5h5L15.900 13h4.6M5.700 5h12.600l2.200 8v4.500A1.500 1.500 0 0 1 19 19H5a1.500 1.500 0 0 1-1.500-1.500V13l2.200-8Z"/>',funke:'<path d="M12 3.500 13.900 9.600 20 11.500l-6.100 1.900L12 19.500l-1.900-6.100L4 11.500l6.100-1.900L12 3.500Z"/>',haken:'<path d="m5 12.500 4.500 4.500L19 7.500"/>',x:'<path d="m6 6 12 12M18 6 6 18"/>',pfeil:'<path d="m9 6 6 6-6 6"/>',mehr:'<path d="M6 12h.01M12 12h.01M18 12h.01"/>',notiz:'<path d="M6 3.500h8.500L19 8v12.500H6a1 1 0 0 1-1-1v-15a1 1 0 0 1 1-1ZM9 12h6M9 16h4"/>',herz:'<path d="M12 20s-8-4.700-8-10.500A4.500 4.500 0 0 1 12 7a4.500 4.500 0 0 1 8 2.500C20 15.300 12 20 12 20Z"/>'};
const ic = n => `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${I[n]}</svg>`;
const such = (p,q) => q.toLowerCase().split(/\s+/).every(t=>[name(p),p.w,p.ort,p.b,p.f,p.notiz,...p.tel.map(x=>x[1].replace(/ /g,""))].join(" ").toLowerCase().includes(t));
