"""Scheduled production ingestion for the leagu            print(
                f"RÈGLEMENT — {settlement['newly_settled']} nouveaux résultats ; "
                f"total={settlement['total_settled']} ; taux de réussite={settlement['hit_rate']:.1%} ; "
                f"sélections avec cote réelle={settlement['priced_selections']} ; "
                f"ROI calculable={settlement['roi_percent']:.1f}%"
            )
            if settlement["priced_selections"] == 0:
                print("ROI — non calculable : aucune cote bookmaker réelle n'est enregistrée.")
            for market_report in report_by_market(store):
                print(
                    f"PERFORMANCE MARCHÉ — {market_report['market']}: "
                    f"{market_report['settled']} réglées ; "
                    f"réussite={market_report['hit_rate']:.1%} ; "
                    f"cotes réelles={market_report['priced']} ; "
                    f"profit={market_report['profit_units']:.2f} unités"
                )
        
        else:
            print("RÈGLEMENT — différé : collecte partielle ; aucun match n'est réglé sur une base incomplète.")

        now = datetime.now(timezone.utc)
        engine = FootballAnalysisEngine(min_history=5, min_venue_history=3)
        ready = abstained = 0
        daily_candidates: dict[str, list[tuple[str, object]]] = {}
        odds_enabled = os.getenv("UB200_ENABLE_ODDS_COLLECTION", "true").strip().lower() in {"1", "true", "yes", "on"}
        odds_client = None
        if odds_enabled:
            try:
                odds_client = TheOddsAPIClient()
                print("COTES — collecte activée explicitement ; les appels peuvent consommer le quota du fournisseur.")
            except ProviderError as exc:
                print(f"COTES — collecte demandée mais indisponible : {exc}")
    
        for competition in collected_competitions:
            fixtures = store.upcoming_fixtures(competition, after=now, limit=100)
            print(f"FENÊTRE — {competition}: {len(fixtures)} rencontres à analyser")
            for fixture in fixtures:
                match_labels[fixture.match_id] = f"{fixture.home_team_name or fixture.home_team_id} - {fixture.away_team_name or fixture.away_team_id}"
            odds_by_match = store.latest_market_odds(
                [fixture.match_id for fixture in fixtures],
                since=(now - timedelta(hours=26)).isoformat(),
            )
            if odds_client is not None and fixtures:
                from ub200_intelligence.providers.odds_api import SPORT_KEYS
                if competition not in SPORT_KEYS:
                    print(f"COTES — {competition}: aucun sport-key mappé; aucune cote inventée.")
                else:
                    check_key = f"daily-odds-check-v2:{competition}"
                    checked = store.get_provider_payload(
                        "the-odds-api", check_key, max_age_hours=24.0
                    )
                    if checked is None:
                        markets = "h2h,totals" if competition in {"PL", "PD", "SA"} else "h2h"
                        estimated_cost = len(markets.split(","))
                        remaining = (
                            int(odds_client.quota_remaining)
                            if odds_client.quota_remaining and str(odds_client.quota_remaining).isdigit()
                            else None
                        )
                        if remaining is not None and remaining < estimated_cost:
                            store.upsert_provider_payload(
                                "the-odds-api", check_key,
                                {"status": "skipped_quota", "markets": markets},
                                now.isoformat(),
                            )
                            print(
                                f"COTES — {competition}: différée, quota restant {remaining}, "
                                f"coût estimé {estimated_cost}."
                            )
                        else:
                            try:
                                snapshots = odds_client.get_snapshots(
                                    competition, fixtures, now.isoformat(), markets=markets
                                )
                                saved = store.upsert_market_snapshots(snapshots)
                                print(
                                    f"COTES API — {competition}: événements reçus={odds_client.events_received} ; "
                                    f"appariés={odds_client.events_matched} ; "
                                    f"lignes de cotes={saved} ; région={odds_client.regions}"
                                )
                                store.upsert_provider_payload(
                                    "the-odds-api", check_key,
                                    {"status": "success", "markets": markets, "snapshots": saved,
                                     "events_received": odds_client.events_received,
                                     "events_matched": odds_client.events_matched,
                                     "quota_remaining": odds_client.quota_remaining},
                                    now.isoformat(),
                                )
                                odds_by_match = store.latest_market_odds(
                                    [fixture.match_id for fixture in fixtures],
                                    since=(now - timedelta(hours=26)).isoformat(),
                                )
                                print(
                                    f"COTES RÉELLES — {competition}: {saved} lignes bookmaker "
                                    f"enregistrées; marchés={markets}"
                                )
                                if odds_client.quota_remaining is not None:
                                    print(
                                        f"QUOTA ODDS API — restant={odds_client.quota_remaining}; "
                                        f"utilisé={odds_client.quota_used}; dernier coût={odds_client.quota_last_cost}"
                                    )
                            except ProviderError as exc:
                                store.upsert_provider_payload(
                                    "the-odds-api", check_key,
                                    {"status": "provider_error", "error": str(exc)[:180]},
                                    now.isoformat(),
                                )
                                print(f"COTES — {competition}: fournisseur indisponible ({exc})")
                    else:
                        print(
                            f"COTES — {competition}: collecte quotidienne déjà effectuée "
                            f"({checked.get('status', 'cache')}); "
                            f"événements={checked.get('events_received', '?')} ; "
                            f"appariés={checked.get('events_matched', '?')} ; "
                            f"lignes={checked.get('snapshots', '?')} ; prix récents réutilisés."
                        )
            quote_rows = sum(len(markets) for markets in odds_by_match.values())
            if fixtures:
                print(
                    f"COTES DISPONIBLES — {competition}: {quote_rows} prix/marchés réels "
                    f"sur {len(odds_by_match)} matchs avec prix / {len(fixtures)} matchs à venir; "
                    f"fraîcheur maximale=26h"
                )
            for fixture in fixtures:
                competition_history = store.load_history(
                    competition, before=fixture.kickoff
                )
                try:
                    league_home, league_away = store.league_goal_averages(
                        competition_history
                    )
                except ValueError:
                    abstained += 1
                    print(
                        f"ABSTENTION — {competition} / {fixture.match_id}: "
                        "historique de compétition terminé insuffisant"
                    )
                    continue
                team_history = store.load_team_history(
                    [fixture.home_team_id, fixture.away_team_id],
                    before=fixture.kickoff,
                )
                combined_history = {
                    (
                        item.competition_id, item.kickoff,
                        item.home_team_id, item.away_team_id,
                    ): item
                    for item in [*competition_history, *team_history]
                }
                history = list(combined_history.values())
                result = engine.analyze(
                    fixture, history,
                    league_home_goals=league_home,
                    league_away_goals=league_away,
                    external_team_stats=api_team_stats.get(competition, {}),
                )
                if not result.ready:
                    abstained += 1
                    print(f"ABSTENTION — {competition} / {fixture.match_id}: {','.join(result.reasons)}")
                    continue
    
                ready += 1
                p = result.probabilities
                generated_at = now.isoformat()
                store.upsert_model_prediction(
                    fixture.match_id,
                    "dixon-coles-multimarket-v1",
                    generated_at,
                    result.expected_goals_home,
                    result.expected_goals_away,
                    asdict(p),
                )
                market_rows = derive_markets(
                    engine.poisson.score_matrix(result.expected_goals_home, result.expected_goals_away)
                )
                stored_markets = store.upsert_market_probabilities(
                    fixture.match_id,
                    "dixon-coles-multimarket-v1",
                    generated_at,
                    market_rows,
                )
                risk_evidence = store.recent_team_risk_evidence(
                    [fixture.home_team_id, fixture.away_team_id],
                    since=(datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),
                )
                if risk_evidence:
                    affected = ", ".join(
                        sorted(
                            team_name_map.get(team_id, team_id)
                            for team_id in risk_evidence
                        )
                    )
                    abstained += 1
                    print(
                        f"ABSTENTION — {fixture.match_id}: indisponibilité/blessure "
                        f"signalée récemment par RSS ({affected}); sélection suspendue "
                        "jusqu'à corroboration."
                    )
                    continue
                offered = odds_by_match.get(fixture.match_id, {})
                priced_shortlist = screen_value(
                    market_rows, offered,
                    min_probability=0.55,
                    min_expected_value=0.03,
                    max_selections=5,
                ) if offered else []
                shortlist = priced_shortlist if offered else model_shortlist(market_rows)
                if shortlist:
                    local_date = fixture.kickoff.astimezone(ZoneInfo("Africa/Porto-Novo")).date().isoformat()
                    daily_candidates.setdefault(local_date, []).extend(
                        (fixture.match_id, selection) for selection in shortlist
                    )
                print(
                    f"ANALYSE PRÊTE — {competition}: {fixture.home_team_name} - "
                    f"{fixture.away_team_name}; 1X2={p.home_win:.3f}/{p.draw:.3f}/{p.away_win:.3f}; "
                    f"{stored_markets} probabilités multi-marchés sauvegardées"
                )
    
        for selection_date, candidates in sorted(daily_candidates.items()):
            candidates.sort(key=lambda pair: (pair[1].expected_value is not None, pair[1].expected_value or 0.0, pair[1].probability), reverse=True)
            for match_id, selection in candidates[:5]:
                store.upsert_daily_selections(
                    selection_date,
                    match_id,
                    "dixon-coles-multimarket-v1",
                    now.isoformat(),
                    [selection],
                )
                print(
                    f"SELECTION STATISTIQUE — {selection_date} — {match_id}: {selection.market} / "
                    f"{selection.selection}; p={selection.probability:.1%}; "
                    f"cote juste théorique={selection.fair_odds:.2f}; "
                    f"cote bookmaker={selection.offered_odds if selection.offered_odds is not None else 'indisponible'}; "
                    f"EV={selection.expected_value if selection.expected_value is not None else 'non calculée'}"
                )
    else:
        settlement = {
            "newly_settled": 0, "total_settled": 0, "hit_rate": 0.0,
            "priced_selections": 0, "profit_units": 0.0, "roi_percent": 0.0,
        }
        ready = abstained = 0
        daily_candidates = {}
        print(
            "SÉCURITÉ — aucune compétition fraîchement collectée ; analyses et nouvelles sélections suspendues."
        )

    if collection_complete:
        eligible_dates = [
            day for day, items in daily_candidates.items()
            if items and today.isoformat() <= day <= (today + timedelta(days=1)).isoformat()
        ]
        if eligible_dates:
            target_date = min(eligible_dates)
            publish_daily_selection(
                store, target_date, daily_candidates[target_date], match_labels
            )
        else:
            print("PUBLICATION — aucune sélection qualifiée aujourd'hui ou demain")
    else:
        print("PUBLICATION — suspendue : collecte incomplète")

    for row in report_by_market(store):
        print(
            f"PERFORMANCE MARCHÉ — {row['market']}: {row['wins']}/{row['settled']} "
            f"({row['hit_rate']:.1%}) ; cotes réelles={row['priced']} ; "
            f"profit={row['profit_units']:.2f} unités"
        )

    counts = store.summary_counts()
    print("BILAN BASE : " + " | ".join(f"{k}={v}" for k, v in counts.items()))
    print(f"ANALYSES : {ready} prêtes ; {abstained} abstentions")
    print(f"SHORTLIST : {sum(min(len(items), 5) for items in daily_candidates.values())} candidats statistiques au maximum par date locale ; abstention si les seuils ne sont pas atteints")
    print("MARCHÉS : probabilités et cotes théoriques sauvegardées ; aucune cote bookmaker n'est supposée.")
    if not succeeded:
        if rate_limited and store.count_matches() > 0:
            print(
                "MODE DÉGRADÉ — collecte bloquée par la limite fournisseur ; "
                "base conservée, mais analyses, règlement et nouvelles sélections suspendus."
            )
        else:
            print("ÉCHEC — aucun championnat n'a pu être collecté et aucune base exploitable n'est disponible.", file=sys.stderr)
            return 1
    if failed:
        print("AVERTISSEMENT — compétitions non accessibles : " + ", ".join(failed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
