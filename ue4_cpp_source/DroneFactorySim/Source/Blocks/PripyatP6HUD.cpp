#include "PripyatP6HUD.h"
#include "PripyatP6CombatManager.h"
#include "PripyatSoldierPawn.h"
#include "PripyatMothershipPPO.h"
#include "PripyatFpvKamikaze.h"
#include "PripyatALifeDefense.h"

#include "CanvasItem.h"
#include "Engine/Canvas.h"
#include "Engine/Engine.h"
#include "Engine/Font.h"
#include "EngineUtils.h"
#include "Fonts/SlateFontInfo.h"

void APripyatP6HUD::DrawPanelBox(float X, float Y, float W, float H, const FLinearColor& Bg, const FLinearColor& Border)
{
	DrawRect(Bg, X, Y, W, H);
	const float T = 1.5f;
	DrawRect(Border, X, Y, W, T);
	DrawRect(Border, X, Y + H - T, W, T);
	DrawRect(Border, X, Y, T, H);
	DrawRect(Border, X + W - T, Y, T, H);
}

void APripyatP6HUD::DrawCrispText(const FString& Txt, float X, float Y, int32 FontSize, const FLinearColor& Col, bool bCenterX)
{
	if (!Canvas || Txt.IsEmpty()) return;
	if (!CachedFont)
	{
		CachedFont = LoadObject<UFont>(nullptr, TEXT("/Engine/EngineFonts/Roboto.Roboto"));
		if (!CachedFont && GEngine) CachedFont = GEngine->GetMediumFont();
	}
	if (!CachedFont) return;

	FSlateFontInfo FontInfo(CachedFont, FontSize);
	FCanvasTextItem Item(FVector2D(X, Y), FText::FromString(Txt), FontInfo, Col);
	Item.EnableShadow(FLinearColor(0.f, 0.f, 0.f, 0.88f));
	if (bCenterX)
	{
		float TxtW = 0.f, TxtH = 0.f;
		Canvas->StrLen(CachedFont, Txt, TxtW, TxtH);
		const float ApproxW = TxtW * (static_cast<float>(FontSize) / 14.f);
		Item.Position.X = X - 0.5f * ApproxW;
	}
	Canvas->DrawItem(Item);
}

void APripyatP6HUD::DrawDiamond(float X, float Y, float R, const FLinearColor& Col, float Thickness)
{
	if (!Canvas) return;
	DrawLine(X, Y - R, X + R, Y, Col, Thickness);
	DrawLine(X + R, Y, X, Y + R, Col, Thickness);
	DrawLine(X, Y + R, X - R, Y, Col, Thickness);
	DrawLine(X - R, Y, X, Y - R, Col, Thickness);
}

void APripyatP6HUD::DrawWorldDiamondMarker(const FVector& WorldLoc, const FVector& CamLoc, const FRotator& CamRot, const FString& Label, const FLinearColor& Col, float Radius, float HpPct, bool bAllowEdgeArrow, bool bDoubleRing)
{
	if (!Canvas) return;
	const float W = Canvas->ClipX;
	const float H = Canvas->ClipY;
	const float Cx = W * 0.5f;
	const float Cy = H * 0.5f;

	const FVector ToPt = WorldLoc - CamLoc;
	const FRotationMatrix RM(CamRot);
	const FVector CamFwd = RM.GetScaledAxis(EAxis::X);
	const FVector CamRight = RM.GetScaledAxis(EAxis::Y);
	const FVector CamUp = RM.GetScaledAxis(EAxis::Z);

	const bool bInFront = FVector::DotProduct(ToPt, CamFwd) > 10.f;
	const FVector Proj = Canvas->Project(WorldLoc);
	if (bInFront && Proj.X >= 20.f && Proj.X <= W - 20.f && Proj.Y >= 42.f && Proj.Y <= H - 44.f)
	{
		DrawDiamond(Proj.X, Proj.Y, Radius, Col, 2.2f);
		if (bDoubleRing)
		{
			DrawDiamond(Proj.X, Proj.Y, Radius * 0.58f, FLinearColor(1.f, 0.92f, 0.55f, 0.95f), 1.6f);
		}
		DrawCrispText(Label, Proj.X, Proj.Y - Radius - 16.f, 10, Col, true);
		if (HpPct >= 0.f && HpPct < 0.999f)
		{
			DrawRect(FLinearColor(0.08f, 0.12f, 0.16f, 0.85f), Proj.X - 18.f, Proj.Y + Radius + 4.f, 36.f, 5.f);
			DrawRect(Col, Proj.X - 17.f, Proj.Y + Radius + 5.f, 34.f * FMath::Clamp(HpPct, 0.f, 1.f), 3.f);
		}
	}
	else if (bAllowEdgeArrow)
	{
		FVector2D Dir2D(FVector::DotProduct(ToPt, CamRight), -FVector::DotProduct(ToPt, CamUp));
		if (Dir2D.IsNearlyZero()) Dir2D = FVector2D(0.f, -1.f);
		else Dir2D.Normalize();
		const float ScaleX = FMath::Abs(Dir2D.X) / FMath::Max(1.f, Cx - 34.f);
		const float ScaleY = FMath::Abs(Dir2D.Y) / FMath::Max(1.f, (Dir2D.Y < 0.f) ? (Cy - 112.f) : (Cy - 98.f));
		const float EdgeScale = 1.f / FMath::Max(1e-4f, FMath::Max(ScaleX, ScaleY));
		const float EX = FMath::Clamp(Cx + Dir2D.X * EdgeScale, 34.f, W - 34.f);
		const float EY = FMath::Clamp(Cy + Dir2D.Y * EdgeScale, 112.f, H - 98.f);
		DrawDiamond(EX, EY, 7.f, Col, 2.0f);
		const float TxX = FMath::Clamp(EX, 95.f, W - 95.f);
		const float TxY = (EY < Cy) ? (EY + 10.f) : (EY - 21.f);
		DrawCrispText(Label, TxX, TxY, 9, Col, true);
	}
}

void APripyatP6HUD::DrawHUD()
{
	Super::DrawHUD();
	if (!Canvas) return;

	APripyatP6CombatManager* Mgr = nullptr;
	for (TActorIterator<APripyatP6CombatManager> It(GetWorld()); It; ++It)
	{
		Mgr = *It;
		break;
	}
	if (Mgr && Mgr->IsSuppressingHudForCapture())
	{
		return;
	}
	APripyatSoldierPawn* Pawn = Cast<APripyatSoldierPawn>(GetOwningPawn());
	const EP6CameraMode CamMode = Pawn ? Pawn->GetCameraMode() : EP6CameraMode::SoldierAK47;
	const FP6MothershipSystem* MS = Mgr ? Mgr->GetMothershipSys() : nullptr;
	const FP6FpvSwarmSystem* Fpv = Mgr ? Mgr->GetFpvSys() : nullptr;
	const FP6AirDefenseSystem* AD = Mgr ? Mgr->GetAirDefenseSys() : nullptr;

	const float W = Canvas->ClipX;
	const float H = Canvas->ClipY;
	const float Cx = W * 0.5f;
	const float Cy = H * 0.5f;

	// Draw 4:3 FPV goggles pillarboxes FIRST so top tactical bars & kill-feed remain readable
	if (CamMode == EP6CameraMode::FpvGoggles43 && Fpv)
	{
		const float GogglesW = H * (4.f / 3.f);
		const float SideW = FMath::Max(0.f, (W - GogglesW) * 0.5f);
		if (SideW > 2.f)
		{
			DrawRect(FLinearColor(0.01f, 0.01f, 0.01f, 1.f), 0.f, 0.f, SideW, H);
			DrawRect(FLinearColor(0.01f, 0.01f, 0.01f, 1.f), W - SideW, 0.f, SideW, H);
		}
		DrawPanelBox(SideW, 2.f, W - 2.f * SideW, H - 4.f, FLinearColor(0.f, 0.f, 0.f, 0.f), FLinearColor(0.32f, 0.85f, 0.95f, 0.70f));
	}

	// 1. Top Tactical Bar + Native FPS Pill + PPO Mothership Strip
	if (Mgr)
	{
		int32 SA = 0, ST = 72, AA = 0, AT = 38, Stg = 12;
		float Destr = 0.f;
		Mgr->GetHUDCounts(SA, ST, AA, AT, Stg, Destr);
		const int32 SecLeft = FMath::CeilToInt(Mgr->GetMatchTimerLeft());
		const int32 Min = SecLeft / 60;
		const int32 Sec = SecLeft % 60;

		const float TopW = FMath::Min(820.f, W - 240.f);
		const float TopX = Cx - TopW * 0.5f;
		DrawPanelBox(TopX, 10.f, TopW, 34.f, FLinearColor(0.03f, 0.06f, 0.10f, 0.78f), FLinearColor(0.18f, 0.56f, 0.85f, 0.85f));
		const FString ZoneTag = Mgr->IsWholeCityPanoramaActive()
			? TEXT("ПРИПЯТЬ 360° [6 РАЙОНОВ • LOD]")
			: TEXT("РАЙОН Р6 [2K + 4K В УПОР]");
		const FString TopStr = FString::Printf(
			TEXT("%s • %02d:%02d • Пехота: %d/%d • ПВО: %d/%d • Стугна-П: %d • Разгром: %.1f%%"),
			*ZoneTag, Min, Sec, SA, ST, AA, AT, Stg, Destr);
		DrawCrispText(TopStr, TopX + 14.f, 18.f, 12, FLinearColor(0.88f, 0.95f, 1.f, 1.f));

		// FPS pill (top right, crisp)
		const float FpsVal = Mgr->GetLiveFPS();
		const FLinearColor FpsCol = (FpsVal >= 55.f) ? FLinearColor(0.25f, 1.0f, 0.45f, 1.f)
			: ((FpsVal >= 35.f) ? FLinearColor(1.0f, 0.82f, 0.25f, 1.f) : FLinearColor(1.0f, 0.32f, 0.28f, 1.f));
		DrawPanelBox(W - 210.f, 10.f, 198.f, 34.f, FLinearColor(0.03f, 0.05f, 0.08f, 0.84f), FpsCol);
		DrawCrispText(FString::Printf(TEXT("FPS: %.0f  •  %.1f мс"), FpsVal, Mgr->GetLiveFrameMs()), W - 198.f, 17.f, 13, FpsCol);

		const float SafeRight = W - 368.f;
		const float CA = Mgr->GetCrimsonAlpha();
		const float FA = Mgr->GetBarrageFogAlpha();
		const bool bShowAtmo = (CA > 0.04f || FA > 0.04f);
		if (bShowAtmo)
		{
			const FString AtmoTxt = FString::Printf(TEXT("НЕБО %.0f%% • ТУМАН %.0f%%"), CA * 100.f, FA * 100.f);
			DrawPanelBox(14.f, 48.f, 224.f, 26.f, FLinearColor(0.20f, 0.04f, 0.04f, 0.76f), FLinearColor(0.95f, 0.30f, 0.22f, 0.85f));
			DrawCrispText(AtmoTxt, 22.f, 54.f, 10, FLinearColor(1.f, 0.65f, 0.58f, 1.f));
		}

		// Artillery status bar (kept clear of both Atmosphere pill and right-side Salvo cards)
		const float Cd = Mgr->GetArtyCooldownLeft();
		const FString ArtyTxt = (Cd > 0.f)
			? FString::Printf(TEXT("[Q] Д-30 ПЕРЕЗАРЯДКА: %.1f с"), Cd)
			: FString::Printf(TEXT("[Q] АРТА Д-30: %s | [B] АВТО: %s"), *Mgr->GetNextStageLabelRu(), Mgr->IsAutoBarrageEnabled() ? TEXT("ВКЛ") : TEXT("ОТКЛ"));
		const float ArtyX = FMath::Max(TopX + 60.f, bShowAtmo ? 246.f : 16.f);
		const float ArtyW = FMath::Clamp(TopW - 120.f, 260.f, SafeRight - ArtyX - 6.f);
		DrawPanelBox(ArtyX, 48.f, ArtyW, 26.f, FLinearColor(0.04f, 0.05f, 0.08f, 0.72f), FLinearColor(0.28f, 0.44f, 0.62f, 0.75f));
		DrawCrispText(ArtyTxt, ArtyX + 12.f, 52.f, 10, FLinearColor(0.95f, 0.88f, 0.55f, 1.f));

		// Compact PPO Mothership telemetry strip OR Dataset Capture indicator under Artillery bar
		float StripBottomY = 78.f;
		if (Mgr->IsCaptureOverlayActive())
		{
			FString BK, BC;
			int32 Fl = 0;
			bool bIn = false;
			const FVector CamLoc = Mgr->GetActiveCameraLoc();
			const FString Title = Mgr->DescribeBuildingAndFloorAt(CamLoc, BK, BC, Fl, bIn);
			const FString CatTag = (BC == TEXT("key_building"))
				? TEXT("СИНИЙ • ГЛАВНОЕ")
				: ((BC == TEXT("highrise_9")) ? TEXT("КРАСНЫЙ • 9-ЭТАЖКА") : ((BC == TEXT("wide_building")) ? TEXT("ЖЁЛТЫЙ • ШИРОКОЕ") : TEXT("УЛИЦА")));
			const FLinearColor CatCol = (BC == TEXT("key_building"))
				? FLinearColor(0.22f, 0.72f, 1.0f, 0.95f)
				: ((BC == TEXT("highrise_9")) ? FLinearColor(1.0f, 0.25f, 0.25f, 0.95f) : ((BC == TEXT("wide_building")) ? FLinearColor(1.0f, 0.86f, 0.16f, 0.95f) : FLinearColor(0.60f, 0.75f, 0.90f, 0.85f)));
			const FString FloorTxt = (Fl <= 0) ? TEXT("Снаружи/улица") : FString::Printf(TEXT("Этаж %d%s"), Fl, bIn ? TEXT(" (внутри)") : TEXT(""));
			const FString ModeTxt = (Pawn && Pawn->IsDatasetFreeFly()) ? TEXT("FPV-ПОЛЁТ [V]") : TEXT("ПЕШКОМ [V]");
			const FString PauseTxt = Mgr->IsCaptureCombatPaused() ? TEXT("ПАУЗА БОЯ [P]") : TEXT("БОЙ АКТИВЕН [P]");
			const FString CapLine = FString::Printf(TEXT("РАЗМЕТКА: [%s] %s • %s • %s • %s • КАДРОВ: %d  ([F8] Снять без HUD)"),
				*CatTag, *Title, *FloorTxt, *ModeTxt, *PauseTxt, Mgr->GetDatasetSavedCount());
			const float CapW = FMath::Min(960.f, SafeRight - 16.f);
			DrawPanelBox(16.f, 78.f, CapW, 24.f, FLinearColor(0.03f, 0.05f, 0.09f, 0.84f), CatCol);
			DrawCrispText(CapLine, 26.f, 83.f, 10, CatCol);
			StripBottomY = 106.f;
		}
		else if (MS && Fpv && AD)
		{
			const FString CtrlMode = MS->IsBotControlled() ? TEXT("ИИ PPO [M]") : TEXT("РУЧН [M]");
			const FString HpPart = MS->IsDowned()
				? FString::Printf(TEXT("СБИТА %.0fс"), MS->GetDownedRespawnLeft())
				: FString::Printf(TEXT("HP %.0f"), MS->GetHP());
			const FString FlarePart = AD->HasActiveFlare()
				? FString::Printf(TEXT("РСП-30 %.0fс"), AD->GetFlareTimeLeft())
				: TEXT("РСП-30 нет");
			const FString PpoLine = FString::Printf(
				TEXT("МАТКА %s • %s • Д:%.0fм • %s | %s • FPV:%d/%d • Вид:%dр • Ох:%d/%d • %s"),
				*CtrlMode, *HpPart, MS->GetMinBotDistM(),
				*MS->GetMoveDecisionRu(), *MS->GetStrikeDecisionRu(),
				Fpv->GetAmmo(), Fpv->GetMaxAmmo(),
				MS->GetPlayerSpottedCount(), Fpv->GetActivePlayerHunterCount(), Mgr->GetConfig().PlayerHunterFpvCount,
				*FlarePart);
			const float PpoW = FMath::Min(860.f, SafeRight - 16.f);
			const float PpoX = FMath::Max(16.f, SafeRight - PpoW);
			const FLinearColor PpoBorder = MS->IsUnderFire()
				? FLinearColor(1.f, 0.30f, 0.22f, 0.90f)
				: (MS->IsBotControlled() ? FLinearColor(0.95f, 0.55f, 0.22f, 0.80f) : FLinearColor(0.25f, 0.82f, 0.95f, 0.85f));
			DrawPanelBox(PpoX, 78.f, PpoW, 24.f, FLinearColor(0.03f, 0.05f, 0.09f, 0.78f), PpoBorder);
			DrawCrispText(PpoLine, PpoX + 10.f, 83.f, 9, FLinearColor(0.92f, 0.95f, 1.f, 1.f));
			StripBottomY = 106.f;
		}

		// Enemy proximity alert banner (D-30 / FPV threat, clamped clear of right-side Kill Feed)
		FString AlertTxt = MS ? MS->GetAlertBannerRu() : FString();
		if (AlertTxt.IsEmpty() && Pawn && CamMode == EP6CameraMode::SoldierAK47 && Fpv && Fpv->GetActiveDroneCount() > 0)
		{
			float HunterDistM = 999.f;
			FString HunterPhaseRu;
			const int32 ActiveHunters = Fpv->GetActivePlayerHunterCount();
			if (ActiveHunters > 0 && Fpv->GetNearestPlayerHunterStatus(Pawn->GetActorLocation(), HunterDistM, HunterPhaseRu))
			{
				const FString PpoDec = Fpv->GetActiveHunterDecisionSummaryRu();
				AlertTxt = PpoDec.IsEmpty()
					? FString::Printf(TEXT("ОХОТА НА ВАС: %d/%d FPV МАТКИ (ближ. %.0f м • %s) — АК-47!"),
						ActiveHunters, Mgr->GetConfig().PlayerHunterFpvCount, HunterDistM, *HunterPhaseRu)
					: FString::Printf(TEXT("ОХОТА PPO: %d/%d (%.0f м • %s) | %s"),
						ActiveHunters, Mgr->GetConfig().PlayerHunterFpvCount, HunterDistM, *HunterPhaseRu, *PpoDec);
			}
			else
			{
				float ThreatDistM = 999.f;
				Fpv->HasThreatNearPoint(Pawn->GetActorLocation(), 95000.f, ThreatDistM);
				AlertTxt = FString::Printf(TEXT("В ВОЗДУХЕ РОЙ FPV МАТКИ (%d шт., ближ. %.0f м) — СБИВАЙТЕ АК-47 или [X] РСП-30!"),
					Fpv->GetActiveDroneCount(), ThreatDistM);
			}
		}
		if (!AlertTxt.IsEmpty())
		{
			const float AlertW = FMath::Min(680.f, SafeRight - 24.f);
			const float AlertX = FMath::Max(16.f, FMath::Min(Cx - AlertW * 0.5f, SafeRight - AlertW));
			DrawPanelBox(AlertX, StripBottomY, AlertW, 24.f, FLinearColor(0.36f, 0.04f, 0.04f, 0.88f), FLinearColor(1.f, 0.22f, 0.18f, 0.98f));
			DrawCrispText(AlertTxt, AlertX + AlertW * 0.5f, StripBottomY + 5.f, 10, FLinearColor(1.f, 0.88f, 0.82f, 1.f), true);
			StripBottomY += 28.f;
		}

		// Streak & Status banners (clamped clear of right-side Salvo/KillFeed)
		const FString Streak = Mgr->GetStreakBannerRu();
		if (!Streak.IsEmpty())
		{
			const float StW = FMath::Min(500.f, SafeRight - 24.f);
			const float StX = FMath::Max(16.f, FMath::Min(Cx - StW * 0.5f, SafeRight - StW));
			DrawPanelBox(StX, StripBottomY, StW, 30.f, FLinearColor(0.32f, 0.05f, 0.05f, 0.86f), FLinearColor(1.f, 0.75f, 0.20f, 0.95f));
			DrawCrispText(Streak, StX + StW * 0.5f, StripBottomY + 6.f, 13, FLinearColor(1.f, 0.90f, 0.35f, 1.f), true);
			StripBottomY += 34.f;
		}
		const FString Banner = Mgr->GetStatusBannerRu();
		if (!Banner.IsEmpty())
		{
			const float BanW = FMath::Min(660.f, SafeRight - 24.f);
			const float BanX = FMath::Max(16.f, FMath::Min(Cx - BanW * 0.5f, SafeRight - BanW));
			DrawPanelBox(BanX, StripBottomY, BanW, 24.f, FLinearColor(0.03f, 0.09f, 0.14f, 0.82f), FLinearColor(0.25f, 0.72f, 0.96f, 0.85f));
			DrawCrispText(Banner, BanX + 10.f, StripBottomY + 5.f, 10, FLinearColor(0.90f, 0.97f, 1.f, 1.f));
		}

		// Top-Right Kill Feed & Salvo Cards (CS:GO / Dota 2 style)
		float KfY = 52.f;
		for (const FP6SalvoCard& SC : Mgr->GetSalvoCards())
		{
			DrawPanelBox(W - 360.f, KfY, 348.f, 36.f, FLinearColor(0.08f, 0.05f, 0.05f, 0.80f), FLinearColor(0.88f, 0.32f, 0.24f, 0.85f));
			DrawCrispText(FString::Printf(TEXT("ЗАЛП Д-30 #%d (%d/%d сн.) [%s]"), SC.SalvoId, SC.LandedShells, SC.TotalShells, *SC.StageRu),
				W - 352.f, KfY + 3.f, 10, FLinearColor(1.f, 0.82f, 0.75f, 1.f));
			DrawCrispText(FString::Printf(TEXT("Уничт: %d  •  Подб: %d  •  Подавл: %d"), SC.Kills, SC.Damaged, SC.Suppressed),
				W - 352.f, KfY + 18.f, 10, FLinearColor(0.92f, 0.95f, 0.98f, 1.f));
			KfY += 40.f;
		}
		for (const FP6KillFeedItem& KF : Mgr->GetKillFeed())
		{
			DrawPanelBox(W - 360.f, KfY, 348.f, 22.f, FLinearColor(0.03f, 0.04f, 0.07f, 0.78f),
				KF.bIsHVT ? FLinearColor(1.f, 0.75f, 0.22f, 0.85f) : FLinearColor(0.30f, 0.45f, 0.62f, 0.65f));
			const FString BadgePart = KF.BadgeRu.IsEmpty() ? TEXT("") : FString::Printf(TEXT(" [%s]"), *KF.BadgeRu);
			const FString RowTxt = FString::Printf(TEXT("%s [%s]%s -> %s"), *KF.AttackerRu, *KF.WeaponTag.ToUpper(), *BadgePart, *KF.VictimRu);
			DrawCrispText(RowTxt, W - 352.f, KfY + 5.f, 9, KF.bIsHVT ? FLinearColor(1.f, 0.88f, 0.45f, 1.f) : FLinearColor(0.85f, 0.92f, 0.98f, 1.f));
			KfY += 25.f;
		}
	}

	// 2. Mode-Specific Viewport Overlays (Recon UAV | 4:3 FPV Goggles | Soldier AK-47)
	if (CamMode == EP6CameraMode::ReconMothership && MS && Fpv)
	{
		// Optical AI bounding boxes: ALL turn RED when district_p6 is in frame
		const bool bP6InView = MS->IsP6DistrictInView();
		const float ZoomNow = MS->GetCurZoom();
		const TArray<FP6OpticalBox>& Boxes = MS->GetOpticalBoxes();
		if (MS->IsShowingOpticalBoxes())
		{
			for (const FP6OpticalBox& B : Boxes)
			{
				if (B.bIsPlayer) continue;
				if (B.bIsP6District && ZoomNow >= 3.5f) continue;
				if (!B.bIsP6District && !B.bIsTargetable && ZoomNow >= 5.0f) continue;

				const float X1 = B.UVMin.X * W;
				const float Y1 = B.UVMin.Y * H;
				const float BW = FMath::Max(16.f, (B.UVMax.X - B.UVMin.X) * W);
				const float BH = FMath::Max(16.f, (B.UVMax.Y - B.UVMin.Y) * H);

				FLinearColor BoxCol = FLinearColor(0.25f, 0.85f, 1.0f, 0.85f);
				if (bP6InView)
				{
					BoxCol = FLinearColor(1.0f, 0.16f, 0.14f, 0.95f);
				}
				else if (B.bIsP6District)
				{
					BoxCol = FLinearColor(1.0f, 0.28f, 0.55f, 0.92f);
				}
				else if (B.bIsTargetable)
				{
					BoxCol = FLinearColor(1.0f, 0.52f, 0.18f, 0.92f);
				}

				DrawPanelBox(X1, Y1, BW, BH, FLinearColor(BoxCol.R, BoxCol.G, BoxCol.B, 0.05f), BoxCol);
				const FString BoxTag = (B.DistM > 1.f && ZoomNow >= 4.0f)
					? FString::Printf(TEXT("%s %.0f%% • %.0fм"), *B.LabelRu, B.Conf * 100.f, B.DistM)
					: FString::Printf(TEXT("%s %.0f%%"), *B.LabelRu, B.Conf * 100.f);
				DrawCrispText(BoxTag, X1 + 2.f, FMath::Max(4.f, Y1 - 15.f), 10, BoxCol);
			}

			// Render AI-detected player target box on top with distinct tactical highlight & PPO sensor lock status
			for (const FP6OpticalBox& B : Boxes)
			{
				if (!B.bIsPlayer) continue;
				const float X1 = B.UVMin.X * W;
				const float Y1 = B.UVMin.Y * H;
				const float BW = FMath::Max(26.f, (B.UVMax.X - B.UVMin.X) * W);
				const float BH = FMath::Max(42.f, (B.UVMax.Y - B.UVMin.Y) * H);
				const FLinearColor PCol = B.bAiSensorLocked
					? FLinearColor(1.0f, 0.84f, 0.16f, 0.98f)
					: FLinearColor(0.25f, 0.95f, 1.0f, 0.95f);

				DrawPanelBox(X1, Y1, BW, BH, FLinearColor(PCol.R, PCol.G, PCol.B, 0.08f), PCol);
				const float Tk = 3.0f;
				const float Arm = FMath::Clamp(BW * 0.28f, 7.f, 18.f);
				DrawRect(PCol, X1 - 2.f, Y1 - 2.f, Arm, Tk); DrawRect(PCol, X1 - 2.f, Y1 - 2.f, Tk, Arm);
				DrawRect(PCol, X1 + BW + 2.f - Arm, Y1 - 2.f, Arm, Tk); DrawRect(PCol, X1 + BW - 1.f, Y1 - 2.f, Tk, Arm);
				DrawRect(PCol, X1 - 2.f, Y1 + BH - 1.f, Arm, Tk); DrawRect(PCol, X1 - 2.f, Y1 + BH + 2.f - Arm, Tk, Arm);
				DrawRect(PCol, X1 + BW + 2.f - Arm, Y1 + BH - 1.f, Arm, Tk); DrawRect(PCol, X1 + BW - 1.f, Y1 + BH + 2.f - Arm, Tk, Arm);

				const FString TopTag = FString::Printf(TEXT("ЦЕЛЬ ИИ: %s %.0f%% • %.0fм"), *B.LabelRu, B.Conf * 100.f, B.DistM);
				const float TopW = FMath::Max(265.f, static_cast<float>(TopTag.Len()) * 7.8f + 24.f);
				const float TopY = FMath::Max(110.f, Y1 - 24.f);
				DrawPanelBox(X1 - 2.f, TopY, TopW, 20.f, FLinearColor(0.03f, 0.05f, 0.08f, 0.88f), PCol);
				DrawCrispText(TopTag, X1 + 4.f, TopY + 2.f, 11, PCol);

				const FString BotTag = B.bAiSensorLocked
					? TEXT("ЗАХВАТ PPO: АРТА Д-30 (×2.4) • РОЙ FPV (×3.2)")
					: TEXT("ВНЕ АВТОЗАХВАТА PPO (СКРЫТНОСТЬ)");
				const float BotW = FMath::Max(275.f, static_cast<float>(BotTag.Len()) * 6.8f + 16.f);
				const float BotY = FMath::Min(H - 28.f, Y1 + BH + 5.f);
				DrawPanelBox(X1 - 2.f, BotY, BotW, 19.f, FLinearColor(0.03f, 0.05f, 0.08f, 0.88f), PCol);
				DrawCrispText(BotTag, X1 + 4.f, BotY + 2.f, 10, PCol);
			}
		}

		// UAV Gimbal Reticle (pinpoint center dot + corner brackets, no cross)
		const FLinearColor RetCol = MS->IsThermalFLIR()
			? FLinearColor(0.92f, 0.98f, 1.f, 0.92f)
			: FLinearColor(0.24f, 1.f, 0.48f, 0.92f);
		DrawRect(RetCol, Cx - 1.f, Cy - 1.f, 2.f, 2.f);
		// Corner brackets
		const float Br = 46.f;
		const float Bl = 14.f;
		DrawRect(RetCol, Cx - Br, Cy - Br, Bl, 2.f); DrawRect(RetCol, Cx - Br, Cy - Br, 2.f, Bl);
		DrawRect(RetCol, Cx + Br - Bl, Cy - Br, Bl, 2.f); DrawRect(RetCol, Cx + Br - 2.f, Cy - Br, 2.f, Bl);
		DrawRect(RetCol, Cx - Br, Cy + Br - 2.f, Bl, 2.f); DrawRect(RetCol, Cx - Br, Cy + Br - Bl, 2.f, Bl);
		DrawRect(RetCol, Cx + Br - Bl, Cy + Br - 2.f, Bl, 2.f); DrawRect(RetCol, Cx + Br - 2.f, Cy + Br - Bl, 2.f, Bl);

		// Bottom-left Recon Optics, AI Sensor Player Lock & 12 FPV Rack panel
		float PDistM = 0.f, PLimitM = 780.f;
		bool bPHasLOS = false, bPCrouch = false, bPAiLocked = false;
		const bool bPAlive = MS->GetPlayerSensorStatus(PDistM, PLimitM, bPHasLOS, bPCrouch, bPAiLocked);
		const FString PlayerSensorLine = bPAlive
			? FString::Printf(TEXT("СЕНСОР ИИ: %s (%.0fм/%s • %s) • Замечен: %dр (%.0fс) • [V] На себя"),
				bPAiLocked ? TEXT("ЗАХВАТ") : TEXT("СКРЫТ"),
				PDistM, bPCrouch ? TEXT("620м ПРИСЕД") : TEXT("1250м СТОЯ"),
				bPHasLOS ? TEXT("ЛОС") : TEXT("УКРЫТИЕ"),
				MS->GetPlayerSpottedCount(), MS->GetPlayerVisibleTotalS())
			: FString::Printf(TEXT("СЕНСОР ИИ: ВНЕ СТРОЯ • Замечен: %dр (%.0fс) • [V] На себя"),
				MS->GetPlayerSpottedCount(), MS->GetPlayerVisibleTotalS());

		DrawPanelBox(16.f, H - 176.f, 496.f, 144.f, FLinearColor(0.02f, 0.05f, 0.08f, 0.84f), RetCol);
		DrawCrispText(TEXT("БПЛА-МАТКА РАЗВЕДЧИК [2/T] • СТАНДОФФ-УДАРЫ"), 28.f, H - 168.f, 12, RetCol);
		DrawCrispText(FString::Printf(TEXT("ЗУМ: %.1fx [Колесо] • КАМЕРА: %s"),
			MS->GetCurZoom(), MS->IsThermalFLIR() ? TEXT("ТЕПЛОВИЗОР FLIR [F]") : TEXT("ДЕНЬ 4K [F]")),
			28.f, H - 146.f, 11, FLinearColor(0.92f, 0.97f, 1.f, 1.f));
		DrawCrispText(FString::Printf(TEXT("Р6 В КАДРЕ: %s • ЦЕЛЕЙ ИИ: %d • ЗАХВАТ ПВО: %s"),
			bP6InView ? TEXT("ДА (КРАСНЫЕ РАМКИ)") : TEXT("ПОИСК"),
			Boxes.Num(),
			MS->IsVisuallyLocked() ? TEXT("ОПАСНОСТЬ!") : TEXT("ЧИСТО")),
			28.f, H - 126.f, 10, bP6InView ? FLinearColor(1.f, 0.35f, 0.32f, 1.f) : FLinearColor(0.75f, 0.92f, 1.f, 1.f));
		DrawCrispText(PlayerSensorLine, 28.f, H - 106.f, 10,
			bPAiLocked ? FLinearColor(1.f, 0.84f, 0.16f, 1.f) : FLinearColor(0.45f, 0.95f, 0.72f, 1.f));
		const FString ReconCmdHint = Mgr->IsCaptureOverlayActive()
			? TEXT("[O] Рамки ИИ • [V] Полёт FPV • [3] Очки FPV (на паузе без ПВО) • [F8] Кадр")
			: TEXT("[ЛКМ/Q] Д-30 по прицелу • [K] Рой FPV • [V] Камеру на себя • [3] Очки");
		DrawCrispText(ReconCmdHint, 28.f, H - 86.f, 10, FLinearColor(0.98f, 0.85f, 0.38f, 1.f));

		// 12 FPV Carrier Slots visual indicator
		DrawCrispText(FString::Printf(TEXT("ПОДВЕСЫ FPV (%d/12):"), Fpv->GetAmmo()), 28.f, H - 62.f, 10, FLinearColor(0.85f, 0.92f, 1.f, 1.f));
		for (int32 s = 0; s < 12; ++s)
		{
			const bool bLoaded = Fpv->IsSlotLoaded(s);
			DrawRect(bLoaded ? FLinearColor(1.f, 0.65f, 0.15f, 0.95f) : FLinearColor(0.22f, 0.26f, 0.32f, 0.70f),
				176.f + s * 17.f, H - 60.f, 13.f, 12.f);
		}
	}
	else if (CamMode == EP6CameraMode::FpvGoggles43 && Fpv)
	{
		const float GogglesW = H * (4.f / 3.f);
		const float SideW = FMath::Max(0.f, (W - GogglesW) * 0.5f);

		if (Fpv->GetStaticOutLeft() > 0.f)
		{
			// 0.45 s TV Snow / Static Noise scanlines after impact or shootdown
			const int32 Seed = static_cast<int32>(FPlatformTime::Seconds() * 60.0);
			for (int32 i = 0; i < 42; ++i)
			{
				const float SY = ((i * 23 + Seed * 17) % static_cast<int32>(FMath::Max(10.f, H)));
				const float SH = 3.f + ((i + Seed) % 8);
				const float Gray = 0.25f + 0.55f * (((i * 7 + Seed) % 10) / 10.f);
				DrawRect(FLinearColor(Gray, Gray, Gray, 0.65f), SideW + 2.f, SY, W - 2.f * SideW - 4.f, SH);
			}
			DrawPanelBox(Cx - 220.f, Cy - 24.f, 440.f, 48.f, FLinearColor(0.05f, 0.02f, 0.02f, 0.88f), FLinearColor(1.f, 0.28f, 0.22f, 0.95f));
			DrawCrispText(TEXT("ПОТЕРЯ ВИДЕО 5.8 ГГц — ВОЗВРАТ..."), Cx, Cy - 8.f, 14, FLinearColor(1.f, 0.82f, 0.78f, 1.f), true);
		}
		else
		{
			float PitchDeg = 0.f, RollDeg = 0.f;
			Fpv->GetGogglesAttitudeDeg(PitchDeg, RollDeg);
			const float RollRad = FMath::DegreesToRadians(-RollDeg);
			const float HorizonY = Cy + FMath::Clamp(PitchDeg, -35.f, 35.f) * 3.5f;
			const float CosR = FMath::Cos(RollRad);
			const float SinR = FMath::Sin(RollRad);
			const FLinearColor OsDCol(0.88f, 0.98f, 1.0f, 0.88f);
			// Artificial horizon wings
			DrawLine(Cx - 90.f * CosR, HorizonY - 90.f * SinR, Cx - 28.f * CosR, HorizonY - 28.f * SinR, OsDCol, 2.f);
			DrawLine(Cx + 28.f * CosR, HorizonY + 28.f * SinR, Cx + 90.f * CosR, HorizonY + 90.f * SinR, OsDCol, 2.f);

			// Target diamond on goggles screen
			const FVector TNorm = Fpv->GetGogglesTargetScreenNorm();
			if (TNorm.Z > 0.5f)
			{
				const float TX = FMath::Clamp(TNorm.X * W, SideW + 16.f, W - SideW - 16.f);
				const float TY = FMath::Clamp(TNorm.Y * H, 40.f, H - 40.f);
				const FLinearColor TCol(1.f, 0.28f, 0.20f, 0.95f);
				DrawLine(TX, TY - 14.f, TX + 14.f, TY, TCol, 2.f);
				DrawLine(TX + 14.f, TY, TX, TY + 14.f, TCol, 2.f);
				DrawLine(TX, TY + 14.f, TX - 14.f, TY, TCol, 2.f);
				DrawLine(TX - 14.f, TY, TX, TY - 14.f, TCol, 2.f);
				DrawCrispText(TEXT("ЦЕЛЬ ПГ-7ВЛ"), TX, TY + 17.f, 10, TCol, true);
			}

			// Bottom OSD inside 4:3 goggles
			const bool bAcro = Fpv->IsManualAcro();
			DrawPanelBox(SideW + 16.f, H - 110.f, W - 2.f * SideW - 32.f, 76.f,
				FLinearColor(0.02f, 0.04f, 0.07f, 0.78f),
				bAcro ? FLinearColor(1.f, 0.72f, 0.22f, 0.90f) : FLinearColor(0.25f, 0.85f, 1.f, 0.90f));
			DrawCrispText(FString::Printf(TEXT("ОЧКИ FPV 4:3  •  [F6] %s  •  СКОРОСТЬ: %.1f м/с  •  5.8 ГГц RSSI: %.0f%%"),
				bAcro ? TEXT("РУЧНОЙ ACRO (WASD+Мышь, ПКМ-Выровнять)") : TEXT("АВТО-ДОВОДКА ИИ"),
				Fpv->GetGogglesSpeedMps(), Fpv->GetGogglesRssi() * 100.f),
				SideW + 28.f, H - 100.f, 11, FLinearColor(0.95f, 0.98f, 1.f, 1.f));
			DrawCrispText(FString::Printf(TEXT("%s  •  [Q/E] Сменить цель  •  [2] Назад на Матку  •  [1] К бойцу"), *Fpv->GetGogglesHudLineRu()),
				SideW + 28.f, H - 72.f, 10, FLinearColor(0.95f, 0.86f, 0.45f, 1.f));
		}
	}
	else if (Pawn)
	{
		if (Pawn->HasDamageFlash() || Pawn->GetHP() < 35.f)
		{
			const float VigA = Pawn->HasDamageFlash() ? 0.25f : 0.14f;
			DrawRect(FLinearColor(0.85f, 0.05f, 0.05f, VigA), 0.f, 0.f, W, 18.f);
			DrawRect(FLinearColor(0.85f, 0.05f, 0.05f, VigA), 0.f, H - 18.f, W, 18.f);
			DrawRect(FLinearColor(0.85f, 0.05f, 0.05f, VigA), 0.f, 18.f, 18.f, H - 36.f);
			DrawRect(FLinearColor(0.85f, 0.05f, 0.05f, VigA), W - 18.f, 18.f, 18.f, H - 36.f);
		}

		if (Pawn->HasHitMarker())
		{
			const FLinearColor HmCol = Pawn->HasKillMarker() ? FLinearColor(1.f, 0.22f, 0.18f, 1.f) : FLinearColor(1.f, 0.92f, 0.35f, 1.f);
			DrawLine(Cx - 11.f, Cy - 11.f, Cx - 4.f, Cy - 4.f, HmCol, 2.f);
			DrawLine(Cx + 11.f, Cy - 11.f, Cx + 4.f, Cy - 4.f, HmCol, 2.f);
			DrawLine(Cx - 11.f, Cy + 11.f, Cx - 4.f, Cy + 4.f, HmCol, 2.f);
			DrawLine(Cx + 11.f, Cy + 11.f, Cx + 4.f, Cy + 4.f, HmCol, 2.f);
		}

		if (Pawn->IsNearCrate())
		{
			DrawPanelBox(Cx - 170.f, H - 135.f, 340.f, 28.f, FLinearColor(0.06f, 0.18f, 0.08f, 0.85f), FLinearColor(0.32f, 0.95f, 0.48f, 0.95f));
			DrawCrispText(TEXT("[E] Пополнить патроны, ГП-25 и HP"), Cx, H - 129.f, 12, FLinearColor(0.85f, 1.f, 0.88f, 1.f), true);
		}
		else if (!Pawn->GetRoofClimbPromptRu().IsEmpty())
		{
			DrawPanelBox(Cx - 255.f, H - 135.f, 510.f, 28.f, FLinearColor(0.04f, 0.12f, 0.22f, 0.86f), FLinearColor(0.32f, 0.78f, 1.0f, 0.95f));
			DrawCrispText(Pawn->GetRoofClimbPromptRu(), Cx, H - 129.f, 12, FLinearColor(0.88f, 0.96f, 1.f, 1.f), true);
		}
	}

	// Bottom controls strip
	const float BarW = FMath::Min(1280.f, W - 20.f);
	DrawPanelBox(Cx - BarW * 0.5f, H - 26.f, BarW, 22.f, FLinearColor(0.02f, 0.04f, 0.07f, 0.74f), FLinearColor(0.20f, 0.36f, 0.52f, 0.65f));
	const FString BottomHint = (Mgr && Mgr->IsCaptureOverlayActive())
		? TEXT("[P] Пауза | [F8] Скриншот+3D | [V] Полёт FPV | [3] Очки FPV (без ПВО) | [O] Рамки ИИ | [PgUp/PgDn] Этаж +/- | [F9] След. дом | [Esc] Выход")
		: TEXT("[1] Боец | [2/T] Матка | [3] FPV | [P] Пауза боя | [F8] Скриншот без HUD | [E/F7] Крыша | [M] Бот PPO | [Q] Арта | [F] FLIR | [Esc] Выход");
	DrawCrispText(BottomHint, Cx, H - 22.f, 10, FLinearColor(0.78f, 0.86f, 0.95f, 1.f), true);
}
